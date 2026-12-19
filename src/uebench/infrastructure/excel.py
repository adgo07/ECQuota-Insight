from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from uebench.application import gb29446 as gb
from uebench.application.ports import EvaluationWriter
from uebench.application.product_scope import OUTSIDE_SCOPE_MESSAGE, is_in_product_scope
from uebench.domain.models import (
    EnergyLine,
    GRADE_LABELS,
    EvaluationRequest,
    EvaluationResult,
    Grade,
    InputMode,
    InputValue,
    ProductionLine,
    StandardDefinition,
    StandardSelectionMode,
)

from .database import AuditRow, DatabaseManager, ImportBatchRow
from .repositories import AuditRepository, SqlEvaluationRepository


from .excel_template import (
    GB29446_DATA_ROWS,
    GB29446_DATA_SHEET,
    GB29446_DECIMAL_FIELDS,
    GB29446_INSTRUCTIONS_SHEET,
    GB29446_META_FIELDS,
    GB29446_META_HEADERS,
    GB29446_META_SHEET,
    GB29446_PROFILE,
    GB29446_PROFILE_ID,
    GB29446_ROW_BY_FIELD,
    GB29446_TEMPLATE_TITLE,
    GB29446_TEXT_FIELDS,
    GENERIC_PROFILE,
    GENERIC_PROFILE_ID,
    IMPORT_HEADERS,
    IMPORT_SHEETS,
    TEMPLATE_VERSION,
    WorkbookProfile,
    WorkbookTemplateService,
    gb29446_coal_options,
    gb29446_process_options,
)

EXPORT_SHEETS = ["对标结论", "评价信息", "输入数据", "计算过程", "标准依据", "校验与日志"]

# The draft workflow advances to ``committed``. Formal submission advances a
# validated or committed dedicated batch to ``evaluated`` with its record.
STATUS_VALIDATED = "validated"
STATUS_INVALID = "invalid"
STATUS_COMMITTED = "committed"
STATUS_EVALUATED = "evaluated"

WORKBOOK_READ_ERRORS = (OSError, BadZipFile, InvalidFileException, KeyError, ValueError, SyntaxError)

class ImportIssue(BaseModel):
    severity: str
    sheet: str
    cell: str
    message: str


class ImportReport(BaseModel):
    import_id: str
    valid: bool
    profile_id: str = GENERIC_PROFILE_ID
    #: Standard version resolved at validation time.  Formal submission re-resolves
    #: the definition and refuses to proceed when it no longer matches, so a rule
    #: revision installed after validation cannot silently change the result.
    standard_version: str | None = None
    #: Rule revision resolved at validation time (see ``standard_version``).
    rule_revision: int | None = None
    issues: list[ImportIssue] = Field(default_factory=list)
    request: EvaluationRequest | None = None


class EvaluationDraft(BaseModel):
    import_id: str
    request: EvaluationRequest


def _excel_value(value):
    if isinstance(value, float):
        return str(value)
    return value


def _finite_decimal(value, *, sheet: str, cell: str, issues: list[ImportIssue]) -> Decimal | None:
    """Parse a decimal and reject non-finite results.

    ``NaN``/``sNaN``/``Infinity`` are accepted by ``Decimal(str(...))`` but are
    not business values.  The domain guards authoritative inputs too; this keeps
    the failure inside the adapter where a Chinese, cell-anchored message can be
    produced.
    """
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        issues.append(ImportIssue(severity="error", sheet=sheet, cell=cell, message="不是有效十进制数"))
        return None
    if not parsed.is_finite():
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell,
                message="正式数值必须为有限十进制数；不接受 NaN / Infinity。",
            )
        )
        return None
    return parsed


def _decimal_from_cell(value, *, sheet: str, cell: str, issues: list[ImportIssue]) -> Decimal | None:
    """Generic-profile decimal ingress.

    Rejects XLSX numeric float cells and non-finite values; a whole-number
    numeric cell is still accepted here because the generic template uses
    ``openpyxl``-style numeric defaults (for example an allocation ratio of
    ``1``) and the other 46 standards rely on that behaviour.  The GB29446
    profile uses :func:`_lexical_decimal_from_cell`, which requires text.
    """
    if value is None or value == "":
        issues.append(ImportIssue(severity="error", sheet=sheet, cell=cell, message="数值不能为空"))
        return None
    if isinstance(value, float):
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell,
                message=(
                    "正式数值不能使用 XLSX 数值单元格导入：openpyxl 已将其物化为二进制浮点。"
                    "请将单元格设为文本并录入十进制字符串。"
                ),
            )
        )
        return None
    return _finite_decimal(value, sheet=sheet, cell=cell, issues=issues)


def _formula_text(cell) -> str | None:
    """Return the formula text when a cell holds a formula, else ``None``.

    ``data_only=True`` reads the cached result and cannot report that a formula
    exists, so authoritative parsing always consults a ``data_only=False`` view.
    """
    return cell.value if getattr(cell, "data_type", None) == "f" else None


def _lexical_decimal_from_cell(
    cell,
    *,
    sheet: str,
    cell_ref: str,
    issues: list[ImportIssue],
) -> Decimal | None:
    """GB29446 authoritative decimal ingress: text cells only.

    The contract is a single, stable, auditable decimal lexical text ingress:

    * accepted: text ``"560"``, ``"560.25"``, ``"1e3"`` (finite lexical decimal);
    * rejected: XLSX numeric cells (``int`` or ``float``), Excel formulas (with
      or without a cached value), non-finite text, blanks, and booleans.

    Rejecting a numeric *integer* is not a claim that integers are imprecise.
    It removes the last path by which a workbook could hand the domain an
    adapter-manufactured value, so type, provenance and audit stay unambiguous.
    """
    formula = _formula_text(cell)
    if formula is not None:
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell_ref,
                message="正式数值不能使用 Excel 公式，请将计算结果粘贴为文本值后重新导入。",
            )
        )
        return None
    value = cell.value
    if value is None or value == "":
        issues.append(ImportIssue(severity="error", sheet=sheet, cell=cell_ref, message="数值不能为空"))
        return None
    if isinstance(value, bool):
        issues.append(
            ImportIssue(severity="error", sheet=sheet, cell=cell_ref, message="正式数值必须为文本格式的十进制数")
        )
        return None
    if not isinstance(value, str):
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell_ref,
                message=(
                    "正式数值必须使用文本单元格录入十进制字符串。"
                    "当前单元格是 XLSX 数值单元格或公式；请将单元格设为文本后重新录入。"
                ),
            )
        )
        return None
    return _finite_decimal(value.strip(), sheet=sheet, cell=cell_ref, issues=issues)


def _text_from_cell(cell, *, sheet: str, cell_ref: str, issues: list[ImportIssue], allow_blank: bool = True) -> str | None:
    """GB29446 text field ingress: text cells only, formulas rejected."""
    if _formula_text(cell) is not None:
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell_ref,
                message="本字段不能使用 Excel 公式，请粘贴为文本值后重新导入。",
            )
        )
        return None
    value = cell.value
    if value is None or value == "":
        if allow_blank:
            return None
        issues.append(ImportIssue(severity="error", sheet=sheet, cell=cell_ref, message="该字段不能为空"))
        return None
    if not isinstance(value, str):
        issues.append(
            ImportIssue(
                severity="error",
                sheet=sheet,
                cell=cell_ref,
                message="该字段必须使用文本单元格；请将单元格设为文本后重新录入。",
            )
        )
        return None
    return value.strip()


def _gb29446_product_for_coal(standard: StandardDefinition, coal_type: str | None):
    """Resolve coal type onto a product using the definition, never a hardcoded map."""
    if not coal_type:
        return None
    return next(
        (product for product in standard.products if coal_type in product.selection_values.values()),
        None,
    )


def _gb29446_process_is_valid(product, process: str) -> bool:
    """A process is valid when the definition declares its lookup coefficient."""
    for indicator in product.indicators:
        for display in indicator.display_calculations:
            if display.key != "process_factor" or display.formula.op != "lookup":
                continue
            for row in display.formula.rows:
                if row.condition.value == process:
                    return True
    return False


def _has_error(issues: list[ImportIssue]) -> bool:
    return any(issue.severity == "error" for issue in issues)


def _populated_cells(sheet):
    # openpyxl 的公开 iter_rows 会补齐矩形范围。只访问文件中实际保存的单元格，
    # 避免远处的纯格式单元格导致生成大量空白行列。
    return (cell for cell in sheet._cells.values() if cell.value is not None and cell.value != "")


def _keyed_rows(sheet, width: int):
    row_numbers = sorted(cell.row for cell in _populated_cells(sheet) if cell.column == 1 and cell.row > 1)
    for row in row_numbers:
        yield row, tuple(sheet.cell(row=row, column=column) for column in range(1, width + 1))


class WorkbookImportService:
    """Validate workbooks and hand a canonical request to the application layer.

    Formal calculation stays with ``EvaluationService``. The adapter verifies
    the workbook and owns the transaction that stores the record and batch.
    """

    def __init__(
        self,
        database: DatabaseManager,
        audit: AuditRepository | None = None,
        standards=None,
        *,
        evaluations: SqlEvaluationRepository | None = None,
    ) -> None:
        self.database = database
        self.audit = audit or AuditRepository(database)
        self.standards = standards
        self.evaluations = evaluations or SqlEvaluationRepository(database, self.audit)

    # -- validation -------------------------------------------------------
    def validate(self, path: Path) -> ImportReport:
        import_id = str(uuid4())
        issues: list[ImportIssue] = []
        request: EvaluationRequest | None = None
        standard: StandardDefinition | None = None
        profile = GENERIC_PROFILE
        source_sha256 = "0" * 64
        path = path.resolve()
        try:
            source = path.read_bytes()
            source_sha256 = hashlib.sha256(source).hexdigest()
            workbook = load_workbook(BytesIO(source), data_only=False)
        except WORKBOOK_READ_ERRORS as exc:
            issues.append(ImportIssue(severity="error", sheet="工作簿", cell="-", message=str(exc)))
        else:
            try:
                profile, sheet_ok = self._detect_profile(workbook, issues)
                if sheet_ok:
                    if profile.kind == "gb29446":
                        request, standard = self._parse_gb29446(workbook, issues)
                    else:
                        self._validate_fixed_structure(workbook, issues)
                        if not _has_error(issues):
                            request = self._parse_generic(workbook, issues)
            finally:
                workbook.close()
        valid = request is not None and not _has_error(issues)
        report = ImportReport(
            import_id=import_id,
            valid=valid,
            profile_id=profile.profile_id,
            standard_version=standard.version if valid and standard is not None else None,
            rule_revision=standard.rule_revision if valid and standard is not None else None,
            issues=issues,
            request=request if valid else None,
        )
        with self.database.session() as session:
            session.add(
                ImportBatchRow(
                    import_id=import_id,
                    source_file=str(path),
                    source_sha256=source_sha256,
                    status=STATUS_VALIDATED if valid else STATUS_INVALID,
                    payload_json=request.model_dump_json() if request is not None else "{}",
                    validation_json=report.model_dump_json(),
                )
            )
            self.audit.append(
                "WORKBOOK_VALIDATE",
                "import_batch",
                import_id,
                {"valid": valid, "issue_count": len(issues), "profile_id": profile.profile_id},
                session=session,
            )
        return report

    @staticmethod
    def _detect_profile(workbook, issues: list[ImportIssue]) -> tuple[WorkbookProfile, bool]:
        """Resolve the workbook profile from its sheet names.

        Detection is structural, not metadata-based, so a corrupted ``_meta``
        sheet still reports the specific metadata error instead of an opaque
        "unknown template" one.
        """
        actual = list(workbook.sheetnames)
        if actual == list(GB29446_PROFILE.sheet_names):
            return GB29446_PROFILE, True
        if actual == list(GENERIC_PROFILE.sheet_names):
            return GENERIC_PROFILE, True
        issues.append(
            ImportIssue(
                severity="error",
                sheet="工作簿",
                cell="-",
                message=(
                    f"工作表必须严格为 {', '.join(GENERIC_PROFILE.sheet_names)}"
                    f"（通用模板）或 {', '.join(GB29446_PROFILE.sheet_names)}（GB 29446—2019 专用模板）"
                ),
            )
        )
        return GENERIC_PROFILE, False

    @staticmethod
    def _validate_fixed_structure(workbook, issues: list[ImportIssue]) -> None:
        """Reject renamed, reordered, missing, or extra generic template columns.

        The import contract is intentionally strict: a workbook with a custom
        schema must be converted to the official template before it can enter
        the audit trail.  Empty data rows remain allowed; only the header and
        instruction sheet structure is checked here.
        """
        instructions = workbook["填写说明"]
        if instructions["A1"].value != "单位产品能耗对标数据导入模板":
            issues.append(ImportIssue(severity="error", sheet="填写说明", cell="A1", message="模板标题不正确"))
        WorkbookImportService._check_headers(workbook, GENERIC_PROFILE, issues)
        for name, headers in GENERIC_PROFILE.headers.items():
            for row in workbook[name].iter_rows(min_row=2, max_col=len(headers)):
                for cell in row:
                    if cell.data_type in {"f", "e"}:
                        issues.append(ImportIssue(
                            severity="error", sheet=name, cell=cell.coordinate,
                            message="请核对原始资料，填写实际内容，不能使用 Excel 公式或错误值。",
                        ))

    @staticmethod
    def _check_headers(workbook, profile: WorkbookProfile, issues: list[ImportIssue]) -> None:
        for sheet_name, expected in profile.headers.items():
            sheet = workbook[sheet_name]
            actual = [sheet.cell(row=1, column=index).value for index in range(1, len(expected) + 1)]
            if actual != expected:
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=sheet_name,
                        cell="A1",
                        message=f"表头必须严格为：{'、'.join(expected)}",
                    )
                )
            # Anything beyond the declared width must be empty everywhere, not
            # just in the header row.  A column whose header is blank but that
            # carries data below is still a real extra column, so scanning only
            # row 1 would silently accept it.  Merely widening columns by
            # formatting (no content at all) stays compatible.
            first_extra_row = {}
            for cell in _populated_cells(sheet):
                if cell.column > len(expected):
                    first_extra_row[cell.column] = min(first_extra_row.get(cell.column, cell.row), cell.row)
            for column, row in sorted(first_extra_row.items()):
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=sheet_name,
                        cell=f"{get_column_letter(column)}{row}",
                        message="模板不允许增加自定义列",
                    )
                )

    @staticmethod
    def _validate_gb29446_structure(workbook, issues: list[ImportIssue]) -> None:
        instructions = workbook[GB29446_INSTRUCTIONS_SHEET]
        if instructions["A1"].value != GB29446_TEMPLATE_TITLE:
            issues.append(
                ImportIssue(severity="error", sheet=GB29446_INSTRUCTIONS_SHEET, cell="A1", message="模板标题不正确")
            )
        WorkbookImportService._check_headers(workbook, GB29446_PROFILE, issues)
        data = workbook[GB29446_DATA_SHEET]
        for offset, (label, _hint) in enumerate(GB29446_DATA_ROWS, start=2):
            if data.cell(row=offset, column=1).value != label:
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=GB29446_DATA_SHEET,
                        cell=f"A{offset}",
                        message=f"字段行必须严格为：{label}",
                    )
                )

    # -- lifecycle --------------------------------------------------------
    def prepare(self, import_id: str) -> EvaluationDraft:
        """Return the verified formal request without advancing the batch."""
        with self.database.session() as session:
            row = self._get_batch(session, import_id)
            request, identity = self._validated_request(row)
            self._verify_workbook(row, request, identity)
            return EvaluationDraft(import_id=import_id, request=request)

    def submit_for_evaluation(
        self,
        import_id: str,
        evaluate: Callable[[EvaluationRequest, EvaluationWriter], EvaluationResult],
    ) -> EvaluationResult:
        with self.database.session() as session:
            # Acquire the SQLite writer lock before reading the batch. A second
            # submission observes the first commit (or rollback) before proceeding.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = self._get_batch(session, import_id)
            request, identity = self._validated_request(row, allow_evaluated=True)
            if row.status == STATUS_EVALUATED:
                return self._saved_result(session, row, request, identity)

            self._verify_workbook(row, request, identity)

            def save(
                canonical: EvaluationRequest,
                result: EvaluationResult,
                standard: StandardDefinition,
            ) -> None:
                if (standard.id, standard.version, standard.rule_revision) != identity:
                    raise ValueError("该模板对应的标准/规则修订已不是本次评价适用版本，请重新生成模板后填写。")
                self.evaluations.save(canonical, result, standard, session=session)

            result = evaluate(request, save)
            row.status = STATUS_EVALUATED
            self.audit.append(
                "WORKBOOK_EVALUATION",
                "import_batch",
                import_id,
                {
                    "import_id": import_id,
                    "evaluation_id": result.evaluation_id,
                    "source_sha256": row.source_sha256,
                    "profile_id": GB29446_PROFILE_ID,
                },
                session=session,
            )
            return result

    @staticmethod
    def _get_batch(session: Session, import_id: str) -> ImportBatchRow:
        row = session.get(ImportBatchRow, import_id)
        if row is None:
            raise LookupError("导入批次不存在")
        return row

    @staticmethod
    def _validated_request(
        row: ImportBatchRow, *, allow_evaluated: bool = False
    ) -> tuple[EvaluationRequest, tuple[str, str, int]]:
        if row.status not in (STATUS_VALIDATED, STATUS_COMMITTED) and not (
            allow_evaluated and row.status == STATUS_EVALUATED
        ):
            raise ValueError("只有校验通过的导入批次可以评价")
        try:
            recorded = json.loads(row.validation_json)
        except (TypeError, ValueError):
            recorded = None
        if not isinstance(recorded, dict) or recorded.get("profile_id") != GB29446_PROFILE_ID:
            raise ValueError("正式 Excel 评价需要校验通过的 GB 29446—2019 选煤专用模板。")
        version = recorded.get("standard_version")
        revision = recorded.get("rule_revision")
        if recorded.get("valid") is not True or not isinstance(version, str) or not version.strip() or type(revision) is not int:
            raise ValueError("导入批次缺少有效的标准版本或规则修订，请重新校验专用模板。")
        request = EvaluationRequest.model_validate_json(row.payload_json)
        if request.standard_id != gb.GB29446_STANDARD_ID:
            raise ValueError("导入批次的标准与选煤专用模板不一致，请重新校验。")
        return request, (request.standard_id, version, revision)

    def _verify_workbook(
        self, row: ImportBatchRow, request: EvaluationRequest, identity: tuple[str, str, int]
    ) -> None:
        try:
            source = Path(row.source_file).read_bytes()
        except OSError as exc:
            raise ValueError("校验时使用的 Excel 文件已不存在或无法读取，请重新选择文件并重新校验。") from exc
        if hashlib.sha256(source).hexdigest() != row.source_sha256:
            raise ValueError("文件在校验后已发生变化，请重新校验。")

        try:
            workbook = load_workbook(BytesIO(source), data_only=False)
        except WORKBOOK_READ_ERRORS as exc:
            raise ValueError("校验时使用的 Excel 文件已无法读取，请重新选择文件并重新校验。") from exc
        try:
            if tuple(workbook.sheetnames) != GB29446_PROFILE.sheet_names:
                raise ValueError("正式 Excel 评价需要校验通过的 GB 29446—2019 选煤专用模板。")
            issues: list[ImportIssue] = []
            current_request, standard = self._parse_gb29446(workbook, issues)
        finally:
            workbook.close()
        if standard is None or (standard.id, standard.version, standard.rule_revision) != identity:
            raise ValueError(
                "该模板对应的标准/规则修订已不是当前本次评价适用版本，请重新生成模板后填写。"
            )
        if current_request != request:
            raise ValueError("工作簿与导入批次校验的评价数据不一致，请重新校验。")

    def _saved_result(
        self,
        session: Session,
        row: ImportBatchRow,
        request: EvaluationRequest,
        identity: tuple[str, str, int],
    ) -> EvaluationResult:
        # Previously completed batches already link to the result through this audit event.
        links = session.scalars(
            select(AuditRow.details_json).where(
                AuditRow.action == "WORKBOOK_EVALUATION",
                AuditRow.entity_type == "import_batch",
                AuditRow.entity_id == row.import_id,
            ).limit(2)
        ).all()
        if len(links) != 1:
            raise ValueError("已评价批次缺少唯一的对标记录关联，请在对标记录中核对。")
        try:
            details = json.loads(links[0])
        except (TypeError, ValueError):
            details = None
        if (
            not isinstance(details, dict)
            or details.get("import_id") != row.import_id
            or details.get("profile_id") != GB29446_PROFILE_ID
            or details.get("source_sha256") != row.source_sha256
            or not isinstance(details.get("evaluation_id"), str)
        ):
            raise ValueError("已评价批次的对标记录关联不完整，请在对标记录中核对。")
        loaded = self.evaluations.get(details["evaluation_id"])
        if loaded is None:
            raise ValueError("该批次的对标记录已删除或不存在。")
        saved_request, result, standard = loaded
        if saved_request != request or (standard.id, standard.version, standard.rule_revision) != identity:
            raise ValueError("已评价批次与关联的对标记录不一致，请在对标记录中核对。")
        return result

    def commit(self, import_id: str) -> EvaluationDraft:
        """Submit a validated batch as a draft."""
        with self.database.session() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = self._get_batch(session, import_id)
            if row.status != STATUS_VALIDATED:
                raise ValueError("只有验证通过的导入批次可以提交")
            request = EvaluationRequest.model_validate_json(row.payload_json)
            if not self._stored_import_in_product_scope(request.standard_id):
                raise ValueError(OUTSIDE_SCOPE_MESSAGE)
            row.status = STATUS_COMMITTED
            self.audit.append("WORKBOOK_COMMIT", "import_batch", import_id, session=session)
            return EvaluationDraft(import_id=import_id, request=request)

    def _stored_import_in_product_scope(self, standard_id: str) -> bool:
        if not is_in_product_scope(standard_id):
            return False
        standard = self.standards.get_published(standard_id) if self.standards is not None else None
        return standard is None or is_in_product_scope(standard)

    # -- parsing ----------------------------------------------------------
    def _resolve_gb29446_standard(
        self, workbook, issues: list[ImportIssue]
    ) -> tuple[StandardDefinition | None, dict[str, object], date | None]:
        """Resolve the definition this evaluation would actually use.

        Selection goes through the正式 resolver only; the adapter never
        re-implements standard selection (for example ``max(rule_revision)``).
        Returns the resolved definition together with the template metadata that
        the workbook claims, so callers can compare the two.
        """
        if self.standards is None:
            issues.append(
                ImportIssue(severity="error", sheet="工作簿", cell="-", message="标准仓库未配置，无法校验 GB29446 模板")
            )
            return None, {}, None
        data = workbook[GB29446_DATA_SHEET]
        row_of = GB29446_ROW_BY_FIELD
        meta_values = self._read_meta(workbook[GB29446_META_SHEET], issues)
        if _has_error(issues):
            return None, meta_values, None

        evaluation_date = self._read_gb29446_date(data.cell(row=row_of[gb.FIELD_EVALUATION_DATE], column=2), issues)
        if evaluation_date is None:
            return None, meta_values, None

        standard = self.standards.get_for_evaluation(
            gb.GB29446_STANDARD_ID,
            evaluation_date,
            StandardSelectionMode.CURRENT,
        )
        if standard is None:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_DATA_SHEET,
                    cell=f"B{row_of[gb.FIELD_EVALUATION_DATE]}",
                    message="该评价日期没有适用的已发布 GB 29446—2019 规则。",
                )
            )
            return None, meta_values, evaluation_date

        if not is_in_product_scope(standard):
            issues.append(ImportIssue(severity="error", sheet="工作簿", cell="-", message=OUTSIDE_SCOPE_MESSAGE))
            return None, meta_values, evaluation_date
        self._check_meta_against_standard(meta_values, standard, issues)
        if _has_error(issues):
            return None, meta_values, evaluation_date
        return standard, meta_values, evaluation_date

    def _parse_gb29446(
        self, workbook, issues: list[ImportIssue]
    ) -> tuple[EvaluationRequest | None, StandardDefinition | None]:
        self._validate_gb29446_structure(workbook, issues)
        if _has_error(issues):
            return None, None

        data = workbook[GB29446_DATA_SHEET]
        row_of = GB29446_ROW_BY_FIELD

        standard, _meta_values, evaluation_date = self._resolve_gb29446_standard(workbook, issues)
        if standard is None or evaluation_date is None:
            return None, None

        period = self._read_gb29446_choice(
            data.cell(row=row_of[gb.FIELD_PERIOD], column=2),
            gb.GB29446_PERIOD_OPTIONS,
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_PERIOD]}",
            issues=issues,
            field=gb.FIELD_PERIOD,
        )
        custom_period = _text_from_cell(
            data.cell(row=row_of[gb.FIELD_CUSTOM_PERIOD], column=2),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_CUSTOM_PERIOD]}",
            issues=issues,
        ) or ""
        if period == gb.PERIOD_CUSTOM and not custom_period:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_DATA_SHEET,
                    cell=f"B{row_of[gb.FIELD_CUSTOM_PERIOD]}",
                    message="核算周期为“自定义”时必须填写自定义周期。",
                )
            )
        if period != gb.PERIOD_CUSTOM:
            custom_period = ""

        organization = _text_from_cell(
            data.cell(row=row_of[gb.FIELD_ORGANIZATION_NAME], column=2),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_ORGANIZATION_NAME]}",
            issues=issues,
        )
        note = _text_from_cell(
            data.cell(row=row_of[gb.FIELD_NOTES], column=2),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_NOTES]}",
            issues=issues,
        ) or ""

        coal_type = self._read_gb29446_choice(
            data.cell(row=row_of[gb.FIELD_COAL_TYPE], column=2),
            gb29446_coal_options(standard),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_COAL_TYPE]}",
            issues=issues,
            field=gb.FIELD_COAL_TYPE,
        )
        process = self._read_gb29446_choice(
            data.cell(row=row_of[gb.FIELD_WASHING_PROCESS], column=2),
            gb29446_process_options(standard),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_WASHING_PROCESS]}",
            issues=issues,
            field=gb.FIELD_WASHING_PROCESS,
        )

        product = _gb29446_product_for_coal(standard, coal_type)
        if coal_type and product is None:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_DATA_SHEET,
                    cell=f"B{row_of[gb.FIELD_COAL_TYPE]}",
                    message=f"标准中不存在煤种：{coal_type}",
                )
            )
        if product is not None and process and not _gb29446_process_is_valid(product, process):
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_DATA_SHEET,
                    cell=f"B{row_of[gb.FIELD_WASHING_PROCESS]}",
                    message=f"煤种“{coal_type}”不支持选煤工艺“{process}”，请核对标准附录A。",
                )
            )

        electricity = _lexical_decimal_from_cell(
            data.cell(row=row_of[gb.FIELD_ELECTRICITY], column=2),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_ELECTRICITY]}",
            issues=issues,
        )
        raw_coal = _lexical_decimal_from_cell(
            data.cell(row=row_of[gb.FIELD_RAW_COAL], column=2),
            sheet=GB29446_DATA_SHEET,
            cell_ref=f"B{row_of[gb.FIELD_RAW_COAL]}",
            issues=issues,
        )
        if _has_error(issues) or product is None:
            return None, None

        inputs: dict[str, InputValue] = {}
        if process:
            inputs[gb.INPUT_WASHING_PROCESS] = InputValue(value=process)
        if electricity is not None:
            inputs[gb.INPUT_ELECTRICITY] = InputValue(value=str(electricity), unit=gb.UNIT_ELECTRICITY)
        if raw_coal is not None:
            inputs[gb.INPUT_RAW_COAL] = InputValue(value=str(raw_coal), unit=gb.UNIT_RAW_COAL)

        try:
            request = EvaluationRequest(
                evaluation_date=evaluation_date,
                standard_id=standard.id,
                product_id=product.id,
                selection_mode=StandardSelectionMode.CURRENT,
                input_mode=InputMode.DETAIL,
                inputs=inputs,
                organization_name=organization or None,
                notes=gb.encode_period_notes(period or gb.PERIOD_FULL_YEAR, custom_period, note),
            )
        except ValueError as exc:
            issues.append(ImportIssue(severity="error", sheet=GB29446_DATA_SHEET, cell="-", message=str(exc)))
            return None, None
        return request, standard

    @staticmethod
    def _read_meta(meta, issues: list[ImportIssue]) -> dict[str, object]:
        values: dict[str, object] = {}
        for row_number, row in _keyed_rows(meta, len(GB29446_PROFILE.headers[GB29446_META_SHEET])):
            key = row[0].value
            if not key:
                continue
            if key in values:
                issues.append(
                    ImportIssue(severity="error", sheet=GB29446_META_SHEET, cell=f"A{row_number}", message=f"_meta 字段重复：{key}")
                )
                continue
            values[str(key)] = row[1].value
        for field_name in GB29446_META_FIELDS:
            if field_name not in values:
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=GB29446_META_SHEET,
                        cell="A1",
                        message=f"_meta 缺少必需字段：{field_name}",
                    )
                )
                continue
            if values[field_name] in (None, ""):
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=GB29446_META_SHEET,
                        cell="B1",
                        message=f"_meta 字段不能为空：{field_name}",
                    )
                )
        if values.get("adapter_id") not in (None, "", gb.GB29446_EXCEL_ADAPTER_ID):
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_META_SHEET,
                    cell="B2",
                    message=f"adapter_id 必须为 {gb.GB29446_EXCEL_ADAPTER_ID}",
                )
            )
        if values.get("template_version") not in (None, "", gb.GB29446_EXCEL_TEMPLATE_VERSION):
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_META_SHEET,
                    cell="B3",
                    message=f"模板版本不受支持，必须为 {gb.GB29446_EXCEL_TEMPLATE_VERSION}",
                )
            )
        return values

    @staticmethod
    def _check_meta_against_standard(
        meta_values: dict[str, object], standard: StandardDefinition, issues: list[ImportIssue]
    ) -> None:
        """Compare template metadata with the definition this evaluation would use."""
        expected = {
            "standard_id": standard.id,
            "standard_version": standard.version,
            "rule_revision": standard.rule_revision,
        }
        mismatch = False
        for key, value in expected.items():
            if meta_values.get(key) in (None, ""):
                continue
            if str(meta_values[key]) != str(value):
                mismatch = True
        if mismatch:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_META_SHEET,
                    cell="B4",
                    message=(
                        "该模板对应的标准/规则修订已不是当前本次评价适用版本，请重新生成模板后填写。"
                    ),
                )
            )

    @staticmethod
    def _read_gb29446_date(cell, issues: list[ImportIssue]) -> date | None:
        if _formula_text(cell) is not None:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=GB29446_DATA_SHEET,
                    cell=cell.coordinate,
                    message="评价日期不能使用 Excel 公式，请填写日期值。",
                )
            )
            return None
        value = cell.value
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value.strip())
            except ValueError:
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet=GB29446_DATA_SHEET,
                        cell=cell.coordinate,
                        message="评价日期格式应为 yyyy-mm-dd",
                    )
                )
                return None
        issues.append(
            ImportIssue(
                severity="error",
                sheet=GB29446_DATA_SHEET,
                cell=cell.coordinate,
                message="评价日期不能为空",
            )
        )
        return None

    @staticmethod
    def _read_gb29446_choice(
        cell,
        options: list[str],
        *,
        sheet: str,
        cell_ref: str,
        issues: list[ImportIssue],
        field: str,
    ) -> str | None:
        value = _text_from_cell(cell, sheet=sheet, cell_ref=cell_ref, issues=issues, allow_blank=False)
        if value is None:
            return None
        if options and value not in options:
            issues.append(
                ImportIssue(
                    severity="error",
                    sheet=sheet,
                    cell=cell_ref,
                    message=f"{field} 取值不在标准允许范围内：{value}",
                )
            )
            return None
        return value

    def _parse_generic(self, workbook, issues: list[ImportIssue]) -> EvaluationRequest | None:
        info_sheet = workbook["评价信息"]
        info = {}
        for row_number, row in _keyed_rows(info_sheet, len(GENERIC_PROFILE.headers["评价信息"])):
            key = row[0].value
            if not key:
                continue
            if key in info:
                issues.append(
                    ImportIssue(severity="error", sheet="评价信息", cell=f"A{row_number}", message=f"字段重复：{key}")
                )
                continue
            info[key] = _excel_value(row[1].value)
        if str(info.get("template_version")) != TEMPLATE_VERSION:
            issues.append(
                ImportIssue(severity="error", sheet="评价信息", cell="B2", message="模板版本不受支持")
            )
        evaluation_date = info.get("evaluation_date")
        if isinstance(evaluation_date, datetime):
            evaluation_date = evaluation_date.date()
        elif isinstance(evaluation_date, str):
            try:
                evaluation_date = date.fromisoformat(evaluation_date)
            except ValueError:
                issues.append(
                    ImportIssue(severity="error", sheet="评价信息", cell="B3", message="日期格式应为 yyyy-mm-dd")
                )
        if not isinstance(evaluation_date, date):
            issues.append(ImportIssue(severity="error", sheet="评价信息", cell="B3", message="评价日期不能为空"))
        for key, cell in (("standard_id", "B4"), ("product_id", "B5"), ("input_mode", "B6")):
            if not info.get(key):
                issues.append(ImportIssue(severity="error", sheet="评价信息", cell=cell, message=f"{key} 不能为空"))
        try:
            mode = InputMode(str(info.get("input_mode")))
        except ValueError:
            issues.append(
                ImportIssue(severity="error", sheet="评价信息", cell="B6", message="input_mode 必须为 DIRECT 或 DETAIL")
            )
            mode = InputMode.DIRECT

        inputs: dict[str, InputValue] = {}
        for sheet_name in ("适用条件", "实际值"):
            sheet = workbook[sheet_name]
            for row_number, row in _keyed_rows(sheet, len(GENERIC_PROFILE.headers[sheet_name])):
                key = row[0].value
                if not key:
                    continue
                raw_value = row[2].value
                if isinstance(raw_value, float):
                    issues.append(
                        ImportIssue(
                            severity="error",
                            sheet=sheet_name,
                            cell=f"C{row_number}",
                            message=(
                                "正式输入不能使用 XLSX 数值单元格：openpyxl 已将其物化为二进制浮点。"
                                "请将单元格设为文本并录入十进制字符串。"
                            ),
                        )
                    )
                    continue
                value = _excel_value(raw_value)
                if value is None or value == "":
                    issues.append(
                        ImportIssue(severity="error", sheet=sheet_name, cell=f"C{row_number}", message="值不能为空")
                    )
                    continue
                if str(key) in inputs:
                    issues.append(
                        ImportIssue(
                            severity="error",
                            sheet=sheet_name,
                            cell=f"A{row_number}",
                            message=f"输入键重复或同时出现在两个输入表：{key}",
                        )
                    )
                    continue
                inputs[str(key)] = InputValue(value=value, unit=row[3].value, source_note=row[4].value)

        energy_lines: list[EnergyLine] = []
        energy_line_ids: set[str] = set()
        for row_number, row in _keyed_rows(workbook["能源明细"], len(GENERIC_PROFILE.headers["能源明细"])):
            if not row[0].value:
                continue
            line_id = str(row[0].value)
            if line_id in energy_line_ids:
                issues.append(ImportIssue(severity="error", sheet="能源明细", cell=f"A{row_number}", message=f"行ID重复：{line_id}"))
                continue
            energy_line_ids.add(line_id)
            amount = _decimal_from_cell(row[4].value, sheet="能源明细", cell=f"E{row_number}", issues=issues)
            coefficient = _decimal_from_cell(
                row[6].value, sheet="能源明细", cell=f"G{row_number}", issues=issues
            )
            ratio = _decimal_from_cell(row[8].value, sheet="能源明细", cell=f"I{row_number}", issues=issues)
            if None in (amount, coefficient, ratio):
                continue
            try:
                energy_lines.append(
                    EnergyLine(
                        line_id=line_id,
                        energy_name=str(row[1].value or ""),
                        category_key=str(row[2].value) if row[2].value else None,
                        direction=str(row[3].value or "input"),
                        amount=amount,
                        unit=str(row[5].value or ""),
                        standard_coal_coefficient=coefficient,
                        coefficient_unit=str(row[7].value or ""),
                        allocation_ratio=ratio,
                        source_note=row[9].value,
                    )
                )
            except ValueError as exc:
                issues.append(ImportIssue(severity="error", sheet="能源明细", cell=f"A{row_number}", message=str(exc)))

        production_lines: list[ProductionLine] = []
        production_line_ids: set[str] = set()
        for row_number, row in _keyed_rows(workbook["产量与分摊"], len(GENERIC_PROFILE.headers["产量与分摊"])):
            if not row[0].value:
                continue
            line_id = str(row[0].value)
            if line_id in production_line_ids:
                issues.append(ImportIssue(severity="error", sheet="产量与分摊", cell=f"A{row_number}", message=f"行ID重复：{line_id}"))
                continue
            production_line_ids.add(line_id)
            quantity = _decimal_from_cell(row[3].value, sheet="产量与分摊", cell=f"D{row_number}", issues=issues)
            factor = _decimal_from_cell(row[5].value, sheet="产量与分摊", cell=f"F{row_number}", issues=issues)
            if None in (quantity, factor):
                continue
            try:
                production_lines.append(
                    ProductionLine(
                        line_id=line_id,
                        product_name=str(row[1].value or ""),
                        category_key=str(row[2].value) if row[2].value else None,
                        quantity=quantity,
                        unit=str(row[4].value or ""),
                        conversion_factor=factor,
                        qualified=str(row[6].value or "是") == "是",
                        source_note=row[7].value,
                    )
                )
            except ValueError as exc:
                issues.append(
                    ImportIssue(severity="error", sheet="产量与分摊", cell=f"A{row_number}", message=str(exc))
                )
        if any(issue.severity == "error" for issue in issues):
            return None
        try:
            request = EvaluationRequest(
                evaluation_date=evaluation_date,
                standard_id=str(info["standard_id"]),
                product_id=str(info["product_id"]),
                input_mode=mode,
                inputs=inputs,
                energy_lines=energy_lines,
                production_lines=production_lines,
                organization_name=info.get("organization_name") or None,
                project_name=info.get("project_name") or None,
                notes=info.get("notes") or None,
            )
        except ValueError as exc:
            issues.append(ImportIssue(severity="error", sheet="工作簿", cell="-", message=str(exc)))
            return None
        standard = self.standards.get_published(request.standard_id) if self.standards is not None else None
        if not is_in_product_scope(request.standard_id) or (standard is not None and not is_in_product_scope(standard)):
            issues.append(ImportIssue(severity="error", sheet="评价信息", cell="B4", message=OUTSIDE_SCOPE_MESSAGE))
            return None
        if self.standards is not None:
            if standard is None:
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet="评价信息",
                        cell="B4",
                        message=f"未找到已发布标准：{request.standard_id}",
                    )
                )
                return None
            if not any(product.id == request.product_id for product in standard.products):
                issues.append(
                    ImportIssue(
                        severity="error",
                        sheet="评价信息",
                        cell="B5",
                        message=f"产品/工序不属于标准 {standard.number}：{request.product_id}",
                    )
                )
                return None
        return request


class WorkbookExportService:
    def __init__(self, evaluations: SqlEvaluationRepository, audit: AuditRepository | None = None) -> None:
        self.evaluations = evaluations
        self.audit = audit or evaluations.audit

    def export(self, evaluation_id: str, path: Path) -> Path:
        # A record whose stored payload no longer parses propagates
        # ``StorageCorruptionError`` from the repository untouched.  Its message is
        # Chinese and names the corruption, so the UI reports a storage defect
        # instead of the generic "check your input data and units" wording that
        # ``_friendly_error`` produces for ASCII-only library messages.
        loaded = self.evaluations.get(evaluation_id)
        if loaded is None:
            raise LookupError("对标记录不存在")
        request, result, standard = loaded
        if "gb-16780-2021" in {request.standard_id, result.standard_id, standard.id}:
            raise ValueError("水泥多指标 Excel 报告尚未实现，请使用 Word 报告。")
        workbook = Workbook()
        workbook.remove(workbook.active)
        for name in EXPORT_SHEETS:
            workbook.create_sheet(name)
        self._summary(workbook["对标结论"], result)
        self._info(workbook["评价信息"], request, result)
        self._inputs(workbook["输入数据"], request)
        self._trace(workbook["计算过程"], result)
        self._sources(workbook["标准依据"], standard, result)
        self._quality(workbook["校验与日志"], result)
        for sheet in workbook.worksheets:
            self._format_sheet(sheet)
        path = path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
        self.audit.append("WORKBOOK_EXPORT", "evaluation", evaluation_id, {"path": str(path)})
        return path

    @staticmethod
    def _title(sheet, title: str, columns: int) -> None:
        sheet.append([title])
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
        cell = sheet.cell(1, 1)
        cell.font = Font(size=16, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="left", vertical="center")
        sheet.row_dimensions[1].height = 32

    @staticmethod
    def _table_header(sheet, row: int, headers: list[str]) -> None:
        for column, value in enumerate(headers, start=1):
            cell = sheet.cell(row=row, column=column, value=value)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="5B9BD5")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def _summary(self, sheet, result) -> None:
        self._title(sheet, "单位产品能耗对标结论", 14)
        sheet.append(["标准", f"{result.standard_number} {result.standard_title}"])
        sheet.append(["产品/工序", result.product_name])
        sheet.append([])
        headers = [
            "指标", "实际值", "单位", "1级基础限额", "2级基础限额", "3级基础限额",
            "判定结果", "警告", "1级修正后限额", "2级修正后限额", "3级修正后限额",
            "依据页码", "条款/表号", "规则快照哈希",
        ]
        self._table_header(sheet, 5, headers)
        for item in result.results:
            base = item.base_thresholds
            thresholds = item.corrected_thresholds
            sheet.append(
                [
                    item.indicator_name,
                    item.actual_value,
                    item.unit,
                    base.get("LEVEL_1"),
                    base.get("LEVEL_2"),
                    base.get("LEVEL_3"),
                    GRADE_LABELS[item.grade],
                    "；".join(item.warnings),
                    thresholds.get("LEVEL_1"),
                    thresholds.get("LEVEL_2"),
                    thresholds.get("LEVEL_3"),
                    ", ".join(str(ref.page) for ref in item.source_references),
                    "; ".join(filter(None, {ref.clause for ref in item.source_references} | {ref.table for ref in item.source_references})),
                    result.rule_snapshot_sha256,
                ]
            )
        red_fill = PatternFill("solid", fgColor="F4CCCC")
        green_fill = PatternFill("solid", fgColor="D9EAD3")
        sheet.conditional_formatting.add(
            f"G6:G{max(6, sheet.max_row)}",
            FormulaRule(formula=[f'G6="{GRADE_LABELS[Grade.NOT_QUALIFIED]}"'], fill=red_fill),
        )
        sheet.conditional_formatting.add(
            f"G6:G{max(6, sheet.max_row)}",
            FormulaRule(
                formula=["OR(" + ",".join(
                    f'G6="{GRADE_LABELS[grade]}"'
                    for grade in (Grade.LEVEL_1, Grade.LEVEL_2, Grade.LEVEL_3)
                ) + ")"],
                fill=green_fill,
            ),
        )

    def _info(self, sheet, request, result) -> None:
        self._title(sheet, "评价信息", 2)
        rows = [
            ("评价ID", result.evaluation_id),
            ("评价日期", request.evaluation_date),
            ("计算时间", result.evaluated_at.astimezone().replace(tzinfo=None)),
            ("单位名称", request.organization_name),
            ("项目名称", request.project_name),
            ("标准编号", result.standard_number),
            ("标准版本", result.standard_version),
            ("产品/工序", result.product_name),
            ("录入模式", request.input_mode.value),
            ("备注", request.notes),
        ]
        for row in rows:
            sheet.append(row)
        sheet["B3"].number_format = "yyyy-mm-dd"
        sheet["B4"].number_format = "yyyy-mm-dd hh:mm:ss"

    def _inputs(self, sheet, request) -> None:
        self._title(sheet, "输入数据", 9)
        self._table_header(sheet, 3, ["类型", "键/行ID", "名称", "数值", "单位", "方向/合格", "系数", "分摊/折算", "来源/备注"])
        for key, value in request.inputs.items():
            sheet.append(["输入值", key, "", value.value, value.unit, "", "", "", value.source_note])
        for line in request.energy_lines:
            sheet.append(
                [
                    "能源明细",
                    line.line_id,
                    line.energy_name,
                    line.amount,
                    line.unit,
                    line.direction,
                    line.standard_coal_coefficient,
                    line.allocation_ratio,
                    line.source_note,
                ]
            )
        for line in request.production_lines:
            sheet.append(
                [
                    "产量",
                    line.line_id,
                    line.product_name,
                    line.quantity,
                    line.unit,
                    "是" if line.qualified else "否",
                    "",
                    line.conversion_factor,
                    line.source_note,
                ]
            )

    def _trace(self, sheet, result) -> None:
        self._title(sheet, "计算过程", 8)
        self._table_header(sheet, 3, ["指标", "序号", "步骤", "操作", "表达式", "结果", "单位", "警告"])
        for item in result.results:
            if not item.calculation_trace:
                sheet.append([item.indicator_name, "", "", "", "", "", item.unit, "；".join(item.warnings)])
            for step in item.calculation_trace:
                sheet.append(
                    [
                        item.indicator_name,
                        step.sequence,
                        step.label,
                        step.operation,
                        step.expression,
                        step.value,
                        step.unit,
                        "；".join(item.warnings),
                    ]
                )

    def _sources(self, sheet, standard, result) -> None:
        self._title(sheet, "标准依据", 8)
        self._table_header(sheet, 3, ["标准编号", "标准名称", "原文文件", "原文SHA-256", "页码", "条款", "表号", "备注"])
        seen = set()
        for item in result.results:
            for reference in item.source_references:
                key = (reference.page, reference.clause, reference.table, reference.note)
                if key in seen:
                    continue
                seen.add(key)
                sheet.append(
                    [
                        standard.number,
                        standard.title,
                        reference.source_file,
                        reference.source_sha256,
                        reference.page,
                        reference.clause,
                        reference.table,
                        reference.note,
                    ]
                )

    def _quality(self, sheet, result) -> None:
        self._title(sheet, "校验与日志", 3)
        self._table_header(sheet, 3, ["类型", "对象", "信息"])
        sheet.append(["规则快照", result.standard_number, result.rule_snapshot_sha256])
        for warning in result.warnings:
            sheet.append(["评价警告", result.evaluation_id, warning])
        for item in result.results:
            for warning in item.warnings:
                sheet.append(["指标警告", item.indicator_name, warning])
        if sheet.max_row == 4:
            sheet.append(["校验", "评价结果", "未发现警告"])

    @staticmethod
    def _format_sheet(sheet) -> None:
        sheet.sheet_view.showGridLines = False
        if sheet.title == "评价信息":
            sheet.freeze_panes = "A2"
        else:
            header = 5 if sheet.title == "对标结论" else 3
            sheet.freeze_panes = f"A{header + 1}"
            sheet.auto_filter.ref = f"A{header}:{get_column_letter(sheet.max_column)}{sheet.max_row}"
        thin = Side(style="thin", color="D9E2F3")
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if cell.row > 1:
                    cell.border = Border(bottom=thin)
                if isinstance(cell.value, Decimal):
                    # 结果快照按原精度展示，不交由 Excel 浮点格式重新舍入。
                    cell.value = str(cell.value)
                    cell.number_format = "@"
                elif cell.data_type in {"f", "e"}:
                    # 用户文本可恰好以等号开头或形如 #N/A，报告不执行公式。
                    cell.data_type = "s"
        for column_index, column_cells in enumerate(sheet.columns, start=1):
            letter = get_column_letter(column_index)
            maximum = max((len(str(cell.value)) for cell in column_cells if cell.value is not None), default=8)
            sheet.column_dimensions[letter].width = min(max(maximum + 2, 12), 48)
