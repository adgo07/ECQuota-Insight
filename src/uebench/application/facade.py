from __future__ import annotations

import json
import logging
from collections.abc import Collection, Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from uebench.domain.models import (
    AuditEntry,
    EvaluationRequest,
    EvaluationResult,
    EvaluationSummary,
    PackageHistoryEntry,
    StandardDefinition,
    StandardSelectionMode,
)

from .ports import (
    AuditPort,
    BackupPort,
    EvaluationDraftPort,
    ImportReportPort,
    PackageInstallResultPort,
    PackageValidationReportPort,
    StandardPackagePort,
    StandardSourcePort,
    TemplatePort,
    WorkbookExportPort,
    WorkbookImportPort,
    WordReportPort,
)
from .product_scope import is_in_product_scope
from .reporting import ReportView, CementReportView, build_report_view
from .services import EvaluationRepository, EvaluationService, StandardCatalogService, StandardRepository
from .package_reconciliation import PackageReconciliationService, ReconciliationOutcome
from .package_updates import PackageDirectoryService, PackageScanItem

if TYPE_CHECKING:
    from .industry_benchmark import IndustrySnapshot

logger = logging.getLogger(__name__)


def _library_sort_key(definition: StandardDefinition) -> tuple[date, int, str]:
    """Order installed revisions of one standard so the newest one wins.

    Mirrors the repository's own ``desc(effective_date), desc(rule_revision)``
    intent, but states it explicitly instead of depending on row order.
    """
    return (definition.effective_date, definition.rule_revision, definition.version)


def _newest_revision(definitions: Iterable[StandardDefinition]) -> StandardDefinition | None:
    """Return the newest rule revision among ``definitions``, or ``None``.

    The single place where "which revision of this standard does the library
    show" is decided, so the whole-library view and the by-id lookup cannot drift
    apart.
    """
    best: StandardDefinition | None = None
    for item in definitions:
        if best is None or _library_sort_key(item) > _library_sort_key(best):
            best = item
    return best


class ApplicationFacade:
    """UI-neutral application use cases shared by desktop and future adapters."""

    def __init__(
        self,
        *,
        standards: StandardRepository,
        evaluations: EvaluationRepository,
        evaluation_service: EvaluationService,
        template_service: TemplatePort | None = None,
        import_service: WorkbookImportPort | None = None,
        export_service: WorkbookExportPort | None = None,
        word_report_writer: WordReportPort | None = None,
        package_service: StandardPackagePort | None = None,
        backup_service: BackupPort | None = None,
        audit: AuditPort | None = None,
        source_service: StandardSourcePort | None = None,
        catalogue_dir: Path | None = None,
        package_reconciliation_service: PackageReconciliationService | None = None,
        bundled_package_directory: Path | None = None,
        read_database_revision: Callable[[], str | None] | None = None,
    ) -> None:
        self._evaluations = evaluations
        self._evaluation = evaluation_service
        self._template = template_service
        self._import = import_service
        self._export = export_service
        self._word_report_writer = word_report_writer
        self._package = package_service
        self._package_updates = PackageDirectoryService(package_service) if package_service is not None else None
        self._backup = backup_service
        self._audit = audit
        self._source_service = source_service
        self._catalogue_dir = catalogue_dir.resolve() if catalogue_dir is not None else None
        self._catalogue_cache: dict[Path, StandardDefinition | None] = {}
        self._catalog = StandardCatalogService(standards)
        self._package_reconciliation: ReconciliationOutcome | None = None
        self._package_reconciliation_service = package_reconciliation_service
        self._bundled_package_directory = bundled_package_directory
        self._read_database_revision = read_database_revision

    def database_revision(self) -> str | None:
        """读取供诊断显示的当前数据库版本。"""
        if self._read_database_revision is None:
            return None
        return self._read_database_revision()

    def evaluate(self, request: EvaluationRequest) -> EvaluationResult:
        return self._evaluation.evaluate(request)

    def formal_evaluation_block_message(self) -> str | None:
        return self._evaluation.formal_evaluation_block_message()

    def preview_evaluation(self, request: EvaluationRequest) -> EvaluationResult:
        return self._evaluation.preview(request)

    def preview_coke(self, request):
        """预览焦炭专用明细判级，不采用legacy规则或写正式记录。"""
        from .gb21342 import preview_coke

        return preview_coke(request)

    def list_current_standards(self, evaluation_date: date) -> list[StandardDefinition]:
        return self._catalog.list_for_selection(evaluation_date)

    def list_all_standards(self) -> list[StandardDefinition]:
        return self._catalog.list_all()

    def list_library_installed_origins(self) -> dict[tuple[str, str, int], tuple[str, bool] | None]:
        return self._catalog.standards.list_installed_origins()

    def list_library_standards(self) -> list[StandardDefinition]:
        """List installed standards plus read-only catalogue entries.

        Catalogue entries are intentionally not installed into SQLite and are
        never returned by the evaluation-selection methods.  This allows a
        newly added, pending-confirmation standard to be discoverable in the
        library without weakening the ``published`` calculation gate.

        One entry per standard id is returned, and it must be the **newest rule
        revision** of that standard.  A standard can legitimately have several
        revisions installed at once (RS01 keeps superseded revisions so historic
        evaluations stay reproducible), so collapsing them with a bare
        ``{item.id: item}`` would silently keep whichever row the repository
        happened to yield last -- the repository orders by ``desc(rule_revision)``,
        so that was the *oldest* revision.  The library page and the diagnostics
        view then reported the superseded rule as if it were the current one.
        """
        by_id: dict[str, StandardDefinition] = {}
        collected: dict[str, list[StandardDefinition]] = {}
        for item in self.list_all_standards():
            collected.setdefault(item.id, []).append(item)
        for standard_id, revisions in collected.items():
            newest = _newest_revision(revisions)
            if newest is not None:
                by_id[standard_id] = newest
        for item in self._load_catalogue_standards(installed_ids=by_id.keys()):
            by_id.setdefault(item.id, item)
        return sorted(by_id.values(), key=lambda item: (item.number, item.effective_date, item.rule_revision))

    def _load_catalogue_standards(
        self,
        *,
        installed_ids: Collection[str] = (),
        standard_id: str | None = None,
    ) -> list[StandardDefinition]:
        if self._catalogue_dir is None:
            return []

        paths = sorted(self._catalogue_dir.glob("*.json"))
        resources_dir = Path(__file__).resolve().parents[1] / "resources"
        bundled = self._catalogue_dir == (resources_dir / "catalogue").resolve()
        if bundled:
            from .remaining_standards import CATALOGUE_ONLY_IDS

            paths.extend(sorted((resources_dir / "edition_catalogue").glob("*.json")))
            definitions = resources_dir / "quota_previews"
            if not definitions.is_dir():
                definitions = Path(__file__).resolve().parents[3] / "data" / "definitions"
            paths.append(definitions / "gb-29435-2025.json")
            paths.extend(definitions / (sid + ".json") for sid in CATALOGUE_ONLY_IDS)

        loaded: list[StandardDefinition] = []
        for path in paths:
            # Bundled definitions are named after their IDs. Custom catalogue
            # filenames are arbitrary, so always inspect their definitions.
            if bundled and (
                path.stem in installed_ids or (standard_id is not None and path.stem != standard_id)
            ):
                continue
            if path not in self._catalogue_cache:
                try:
                    standard = StandardDefinition.model_validate_json(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    # A bad catalogue file must not prevent the executable
                    # published database from starting.
                    standard = None
                self._catalogue_cache[path] = standard

            standard = self._catalogue_cache[path]
            if (
                standard is not None
                and standard.id not in installed_ids
                and (standard_id is None or standard.id == standard_id)
                and is_in_product_scope(standard)
            ):
                loaded.append(standard)
        return loaded

    def list_historical_standards(self) -> list[StandardDefinition]:
        return self._catalog.list_for_selection(date.today(), StandardSelectionMode.HISTORICAL)

    def list_future_standards(self, evaluation_date: date) -> list[StandardDefinition]:
        return self._catalog.list_for_selection(evaluation_date, StandardSelectionMode.FUTURE)

    def get_standard_for_evaluation(
        self,
        standard_id: str,
        evaluation_date: date,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> StandardDefinition | None:
        return self._catalog.resolve(standard_id, evaluation_date, selection_mode)

    def list_standards_for_selection(
        self,
        evaluation_date: date,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> list[StandardDefinition]:
        return self._catalog.list_for_selection(evaluation_date, selection_mode)

    def get_published_standard(self, standard_id: str) -> StandardDefinition | None:
        return self._catalog.get_published(standard_id)

    def get_standard(self, standard_id: str) -> StandardDefinition | None:
        """Return a catalogue entry for read-only library/source browsing.

        Formal evaluation still resolves through ``get_standard_for_evaluation``
        and therefore accepts published rules only.  This separate lookup lets
        the standard library show a future or pending-confirmation entry and
        explain its status without accidentally making it executable.

        Only the requested id is read.  Building the whole library (one parse per
        installed definition) and then iterating to find one entry was duplicate
        work; the by-id read reuses the same "newest installed revision wins,
        catalogue as fallback" rule as :meth:`list_library_standards`.
        """
        if not is_in_product_scope(standard_id):
            return None
        installed = _newest_revision(self._catalog.list_by_id(standard_id))
        if installed is not None:
            return installed
        catalogue = self._load_catalogue_standards(standard_id=standard_id)
        return catalogue[0] if catalogue else None

    def list_recent_evaluations(self, limit: int = 100) -> list[EvaluationSummary]:
        return self._evaluations.list_recent(limit)

    def query_evaluations(self, *, query: str = "", status: str = "", page: int = 1, page_size: int = 20):
        return self._evaluations.query_page(query=query, status=status, page=page, page_size=page_size)

    def list_ledger_evaluations(self):
        return self._evaluations.list_record_summaries()

    def get_evaluation(
        self,
        evaluation_id: str,
    ) -> tuple[EvaluationRequest, EvaluationResult, StandardDefinition] | None:
        return self._evaluations.get(evaluation_id)

    def get_report_view(self, evaluation_id: str) -> ReportView | CementReportView:
        loaded = self._evaluations.get(evaluation_id)
        if loaded is None:
            raise LookupError("对标记录已删除或不存在。")
        return build_report_view(*loaded)

    def export_word_report(self, evaluation_id: str, path: Path) -> Path:
        if self._word_report_writer is None:
            raise RuntimeError("Word报告服务未配置。")
        return self._word_report_writer.write(self.get_report_view(evaluation_id), path)

    def write_industry(self, snapshot: IndustrySnapshot, path: Path, *, include_trace: bool = True) -> Path:
        """把已生成的试算快照导出为 Word 报告。"""
        if self._word_report_writer is None:
            raise RuntimeError("Word报告服务未配置。")
        return self._word_report_writer.write_industry(snapshot, path, include_trace=include_trace)

    def count_evaluations(self) -> int:
        return self._evaluations.count()

    def find_evaluation_standard_source(self, evaluation_id: str) -> Path | None:
        """只按原评价快照定位原文；不可退回当前标准。"""
        loaded = self._evaluations.get(evaluation_id)
        if loaded is None or self._source_service is None:
            return None
        _request, _result, snapshot = loaded
        return self._source_service.find(snapshot.source_file, snapshot.source_sha256)

    def deleted_evaluations(self):
        return self._evaluations.deleted_summaries()

    def restore_evaluation(self, evaluation_id: str) -> bool:
        return self._evaluations.undelete(evaluation_id)

    def delete_evaluation(self, evaluation_id: str) -> bool:
        return self._evaluations.soft_delete(evaluation_id)

    def create_template(self, path: Path, standard_id: str | None = None) -> Path:
        """Create an import template.

        ``standard_id=None`` produces the generic multi-standard template.
        A standard id resolves the currently effective published definition and
        produces that standard's dedicated template.  Resolution happens here so
        the template service never queries a repository.
        """
        if self._template is None:
            raise RuntimeError("Excel模板服务未配置")
        if standard_id is None:
            return self._template.create_template(path, None)
        standard = self.get_published_standard(standard_id)
        if standard is None:
            raise LookupError(f"未找到已发布标准：{standard_id}")
        return self._template.create_template(path, standard)

    def validate_workbook(self, path: Path) -> ImportReportPort:
        if self._import is None:
            raise RuntimeError("Excel导入服务未配置")
        return self._import.validate(path)

    def commit_workbook(self, import_id: str) -> EvaluationDraftPort:
        """Legacy generic submission (kept for the other standards)."""
        if self._import is None:
            raise RuntimeError("Excel导入服务未配置")
        return self._import.commit(import_id)

    def evaluate_workbook(self, import_id: str) -> EvaluationResult:
        """Evaluate a validated workbook through the shared formal use case."""
        if self._import is None:
            raise RuntimeError("Excel导入服务未配置")
        return self._import.submit_for_evaluation(import_id, self._evaluation.evaluate)

    def export_evaluation(self, evaluation_id: str, path: Path) -> Path:
        if self._export is None:
            raise RuntimeError("Excel导出服务未配置")
        return self._export.export(evaluation_id, path)

    def has_package_service(self) -> bool:
        return self._package is not None

    def reconcile_standard_library(self, directory: Path | None = None) -> ReconciliationOutcome | None:
        """Reconcile the installed library against this software build."""
        service = self._package_reconciliation_service
        if service is None:
            return None
        package_directory = directory or self._bundled_package_directory or Path()
        try:
            outcome = service.reconcile(package_directory)
        except Exception:
            logger.exception("标准库对账失败；保留恢复后的数据并暂停新的正式评价")
            outcome = None
        self._package_reconciliation = outcome
        return outcome

    def record_package_reconciliation(self, outcome: ReconciliationOutcome | None) -> None:
        """记录最近一次启动或恢复后的标准库对账结果。"""
        self._package_reconciliation = outcome

    def last_package_reconciliation(self) -> ReconciliationOutcome | None:
        """返回最近一次启动标准包对账结果；尚未对账时返回 ``None``。

        只读访问器：界面/自检据此说明“本次启动是否安装或升级了内置标准包”，
        不需要（也不允许）自己重新比较版本。
        """
        if self._package_reconciliation is not None:
            return self._package_reconciliation
        service = self._package_reconciliation_service
        return service.last_outcome if service is not None else None

    def list_audit(self, limit: int = 200) -> list[AuditEntry]:
        if self._audit is None:
            return []
        return self._audit.list_recent(limit)

    def scan_package_directory(self, directory: Path, *, recursive: bool = False) -> list[PackageScanItem]:
        if self._package_updates is None:
            raise RuntimeError('标准包服务未配置')
        return self._package_updates.scan(directory, recursive=recursive)

    def discover_package_paths(self, directory: Path, *, recursive: bool = False) -> list[Path]:
        if self._package is None:
            raise RuntimeError("标准包服务未配置")
        discover = getattr(self._package, "discover", None)
        if discover is None:
            return []
        return list(discover(directory, recursive=recursive))

    def preview_package(self, path: Path) -> PackageValidationReportPort:
        if self._package is None:
            raise RuntimeError("标准包服务未配置")
        return self._package.preview(path)

    def install_package(self, path: Path) -> PackageInstallResultPort:
        if self._package is None:
            raise RuntimeError("标准包服务未配置")
        return self._package.install(path)

    def create_backup(self, path: Path) -> Path:
        """User-initiated full environment backup (数据库 + 可重建应用数据).

        Safety backups (migration / package install / pre-restore) are taken by
        the infrastructure services on their own and carry the user's business
        data only; this user-facing entry point keeps the historical "one
        self-contained archive" semantics by asking for the full environment
        explicitly.
        """
        if self._backup is None:
            raise RuntimeError("备份服务未配置")
        return self._backup.create_full_environment(path)

    def create_migration(self, path: Path) -> Path:
        if self._backup is None:
            raise RuntimeError("备份服务未配置")
        return self._backup.create_migration(path)

    def restore_backup(self, path: Path) -> None:
        if self._backup is None:
            raise RuntimeError("备份服务未配置")
        self._backup.restore(path)
        self.reconcile_standard_library()

    def latest_package_manifest(self) -> dict[str, object] | None:
        if self._package is None:
            return None
        loader: Callable[[], object] | None = getattr(self._package, "latest_manifest", None)
        if loader is None:
            return None
        manifest = loader()
        if manifest is None:
            return None
        if hasattr(manifest, "model_dump"):
            return manifest.model_dump(mode="json")
        if isinstance(manifest, dict):
            return manifest
        return json.loads(manifest)

    def list_package_history(self, limit: int = 50) -> list[PackageHistoryEntry]:
        """Return installed package history without exposing database rows to the UI."""
        if self._package is None:
            return []
        loader = getattr(self._package, "list_history", None)
        if loader is None:
            return []
        return list(loader(limit))

    def standard_library_version(self) -> str | None:
        history = self.list_package_history(1)
        return str(history[0].data_version) if history else None

    def find_standard_source(
        self,
        standard_id: str,
        *,
        evaluation_date: date | None = None,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> Path | None:
        """Find the selected standard's source PDF and verify its SHA-256.

        A package upgrade can leave several copies with the same filename in
        different package directories. Matching the hash prevents opening an
        older PDF merely because it happens to be found first.
        """
        standard = (
            self.get_standard(standard_id)
            if evaluation_date is None
            else self.get_standard_for_evaluation(standard_id, evaluation_date, selection_mode)
        )
        if standard is None or self._source_service is None:
            return None
        return self._source_service.find(standard.source_file, standard.source_sha256)
