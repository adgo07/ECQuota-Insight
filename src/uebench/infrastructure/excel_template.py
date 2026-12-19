"""Excel 导入模板布局、生成及样本数据填写。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from uebench.application import gb29446 as gb
from uebench.application.product_scope import OUTSIDE_SCOPE_MESSAGE, is_in_product_scope
from uebench.domain.models import InputMode, StandardDefinition


TEMPLATE_VERSION = "1.1"
IMPORT_SHEETS = ["填写说明", "评价信息", "适用条件", "实际值", "能源明细", "产量与分摊"]
IMPORT_HEADERS = {
    "评价信息": ["字段", "值", "说明"],
    "适用条件": ["键", "名称", "值", "单位", "数据来源/备注"],
    "实际值": ["键", "名称", "值", "单位", "数据来源/备注"],
    "能源明细": ["行ID", "能源名称", "分类键", "方向", "实物量", "实物量单位", "折标系数", "系数单位", "分摊比例", "数据来源/备注"],
    "产量与分摊": ["行ID", "产品名称", "分类键", "产量", "单位", "折算系数", "是否合格", "数据来源/备注"],
}

GENERIC_PROFILE_ID = "ecq.generic.excel.v1"
GB29446_PROFILE_ID = gb.GB29446_EXCEL_ADAPTER_ID

# GB29446 template layout ---------------------------------------------------
GB29446_TEMPLATE_TITLE = "GB 29446—2019 选煤电力消耗限额 评价数据导入模板"
GB29446_INSTRUCTIONS_SHEET = "填写说明"
GB29446_DATA_SHEET = "评价数据"
GB29446_META_SHEET = "_meta"
GB29446_META_HEADERS = ["字段", "值"]
GB29446_META_FIELDS = (
    "adapter_id",
    "template_version",
    "standard_id",
    "standard_version",
    "rule_revision",
)

#: Excel rows of the 评价数据 sheet (field label is column A, value is column B).
GB29446_DATA_ROWS: tuple[tuple[str, str], ...] = (
    (gb.FIELD_ORGANIZATION_NAME, "可选填写"),
    (gb.FIELD_EVALUATION_DATE, "日期，例如 2026-06-01；不得早于标准实施日期"),
    (gb.FIELD_PERIOD, "下拉选择；选“自定义”时填写下一行"),
    (gb.FIELD_CUSTOM_PERIOD, "仅当核算周期为“自定义”时填写"),
    (gb.FIELD_COAL_TYPE, "下拉选择煤种"),
    (gb.FIELD_WASHING_PROCESS, "下拉选择选煤工艺；软件按煤种与工艺校验合法性"),
    (gb.FIELD_ELECTRICITY, "文本格式，录入十进制字符串，例如 560 或 560.25；不要使用 Excel 公式或数值单元格"),
    (gb.FIELD_RAW_COAL, "文本格式，录入十进制字符串，必须大于 0；不要使用 Excel 公式或数值单元格"),
    (gb.FIELD_NOTES, "可选"),
)
GB29446_ROW_BY_FIELD = {label: row for row, (label, _) in enumerate(GB29446_DATA_ROWS, start=2)}


def write_gb29446_template_fields(path: Path, fields: Mapping[str, object]) -> tuple[str, list[int]]:
    """填写自检使用的样本工作簿，并返回写入的表名和行号。"""
    rows = {GB29446_ROW_BY_FIELD[field]: value for field, value in fields.items()}
    workbook = load_workbook(path)
    try:
        sheet = workbook[GB29446_DATA_SHEET]
        for row, value in rows.items():
            sheet.cell(row=row, column=2, value=value)
        workbook.save(path)
    finally:
        workbook.close()
    return GB29446_DATA_SHEET, sorted(rows)

#: Authoritative decimal inputs of the GB29446 template: must be text cells.
GB29446_DECIMAL_FIELDS = (gb.FIELD_ELECTRICITY, gb.FIELD_RAW_COAL)
#: Free-text fields that must be text (or empty).
GB29446_TEXT_FIELDS = (gb.FIELD_ORGANIZATION_NAME, gb.FIELD_CUSTOM_PERIOD, gb.FIELD_NOTES)


@dataclass(frozen=True)
class WorkbookProfile:
    """Immutable description of one workbook layout.

    The generic profile keeps the historical multi-standard template byte for
    byte.  A standard-specific profile (currently only GB29446) shares the same
    Excel infrastructure but owns its sheet structure and parsing rules, so the
    two never depend on a single module-level constant.
    """

    profile_id: str
    template_version: str
    sheet_names: tuple[str, ...]
    headers: dict[str, list[str]] = field(default_factory=dict)
    kind: str = "generic"
    requires_meta_sheet: bool = False


GENERIC_PROFILE = WorkbookProfile(
    profile_id=GENERIC_PROFILE_ID,
    template_version=TEMPLATE_VERSION,
    sheet_names=tuple(IMPORT_SHEETS),
    headers=IMPORT_HEADERS,
    kind="generic",
)

GB29446_PROFILE = WorkbookProfile(
    profile_id=GB29446_PROFILE_ID,
    template_version=gb.GB29446_EXCEL_TEMPLATE_VERSION,
    sheet_names=(GB29446_INSTRUCTIONS_SHEET, GB29446_DATA_SHEET, GB29446_META_SHEET),
    headers={
        GB29446_DATA_SHEET: ["字段", "值", "说明"],
        GB29446_META_SHEET: GB29446_META_HEADERS,
    },
    kind="gb29446",
    requires_meta_sheet=True,
)


def gb29446_process_options(standard: StandardDefinition) -> list[str]:
    """Declared washing-process choices, read from the definition.

    The adapter must not keep its own ``process -> product`` truth table, so the
    option list comes from the domain lookup rows exactly as the GUI reads it.
    """
    options: list[str] = []
    for product in standard.products:
        for indicator in product.indicators:
            for display in indicator.display_calculations:
                if display.key != "process_factor" or display.formula.op != "lookup":
                    continue
                for row in display.formula.rows:
                    value = row.condition.value
                    if isinstance(value, str) and value not in options:
                        options.append(value)
            for definition in product.input_definitions:
                if definition.key == gb.INPUT_WASHING_PROCESS:
                    for choice in definition.choices:
                        if choice not in options:
                            options.append(choice)
    return options


def gb29446_coal_options(standard: StandardDefinition) -> list[str]:
    """Coal-type choices declared by the definition's selection schema."""
    options: list[str] = []
    selection_keys = {level.key for level in standard.selection_schema}
    for product in standard.products:
        for key, value in product.selection_values.items():
            if selection_keys and key not in selection_keys:
                continue
            if value not in options:
                options.append(value)
    return options


class WorkbookTemplateService:
    """Create import templates.

    ``standard_definition`` selects the profile.  The application layer resolves
    the definition, so this service stays free of repository dependencies.
    """

    def create_template(self, path: Path, standard_definition: StandardDefinition | None = None) -> Path:
        if standard_definition is None:
            return self._create_generic(path)
        if not is_in_product_scope(standard_definition):
            raise ValueError(OUTSIDE_SCOPE_MESSAGE)
        if standard_definition.id == gb.GB29446_STANDARD_ID:
            return self._create_gb29446(path, standard_definition)
        raise ValueError(f"标准 {standard_definition.number} 尚未提供专用 Excel 模板；请使用通用模板。")

    # -- generic ----------------------------------------------------------
    def _create_generic(self, path: Path) -> Path:
        workbook = Workbook()
        workbook.remove(workbook.active)
        for name in GENERIC_PROFILE.sheet_names:
            workbook.create_sheet(name)
        self._instructions(workbook["填写说明"])
        self._evaluation_info(workbook["评价信息"])
        self._generic_inputs(workbook["适用条件"])
        self._generic_inputs(workbook["实际值"])
        self._energy_lines(workbook["能源明细"])
        self._production_lines(workbook["产量与分摊"])
        for sheet in workbook.worksheets:
            sheet.sheet_view.showGridLines = False
            sheet.freeze_panes = "A2"
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
        return path

    # -- GB29446 reference standard ---------------------------------------
    def _create_gb29446(self, path: Path, standard: StandardDefinition) -> Path:
        workbook = Workbook()
        workbook.remove(workbook.active)
        workbook.create_sheet(GB29446_INSTRUCTIONS_SHEET)
        workbook.create_sheet(GB29446_DATA_SHEET)
        meta_sheet = workbook.create_sheet(GB29446_META_SHEET)

        self._gb29446_instructions(workbook[GB29446_INSTRUCTIONS_SHEET])
        self._gb29446_data(workbook[GB29446_DATA_SHEET], standard)
        self._gb29446_meta(meta_sheet, standard)

        # Hidden is a usability aid only; the importer validates metadata
        # strictly, so hiding is never treated as a security measure.
        meta_sheet.sheet_state = "hidden"

        for sheet in workbook.worksheets:
            sheet.sheet_view.showGridLines = False
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
        return path

    def _gb29446_instructions(self, sheet) -> None:
        sheet["A1"] = GB29446_TEMPLATE_TITLE
        sheet["A1"].font = Font(size=16, bold=True, color="1F4E78")
        sheet.merge_cells("A1:D1")
        notes = [
            "本模板只用于 GB 29446—2019 一次评价。模板版本、工作表名称和 _meta 内容不可修改。",
            "请在“评价数据”表按字段填写；带下拉箭头的字段请使用下拉选择。",
            f"{gb.FIELD_ELECTRICITY} 与 {gb.FIELD_RAW_COAL} 必须使用文本格式录入十进制字符串（例如 560、560.25、1e3）。",
            "不要使用 Excel 公式或 XLSX 数值单元格填写正式数值；请把计算结果粘贴为文本值。",
            "本表不提供折算系数 k、单位产品电耗 e_d 或等级判断；这些结果全部由软件按标准正式计算。",
            "填写完成后在软件中选择该文件并点击校验，确认识别摘要后再提交评价。",
        ]
        for row, note in enumerate(notes, start=3):
            sheet.cell(row=row, column=1, value=f"{row - 2}. {note}")
        sheet.column_dimensions["A"].width = 96

    def _gb29446_data(self, sheet, standard: StandardDefinition) -> None:
        self._header(sheet, ["字段", "值", "说明"])
        for label, hint in GB29446_DATA_ROWS:
            sheet.append([label, None, hint])

        # Dropdowns: periods, coal types and all declared processes.  The same
        # full process list is offered for both coal types; the importer then
        # validates the coal/process combination against the definition.
        row_of = GB29446_ROW_BY_FIELD

        period_validation = DataValidation(
            type="list",
            formula1='"' + ",".join(gb.GB29446_PERIOD_OPTIONS) + '"',
            allow_blank=False,
        )
        sheet.add_data_validation(period_validation)
        period_validation.add(sheet.cell(row=row_of[gb.FIELD_PERIOD], column=2))

        coal_options = [
            value
            for level in standard.selection_schema
            for product in standard.products
            for key, value in product.selection_values.items()
            if key == level.key
        ]
        coal_options = list(dict.fromkeys(coal_options))
        if coal_options:
            coal_validation = DataValidation(
                type="list", formula1='"' + ",".join(coal_options) + '"', allow_blank=False
            )
            sheet.add_data_validation(coal_validation)
            coal_validation.add(sheet.cell(row=row_of[gb.FIELD_COAL_TYPE], column=2))

        process_options = gb29446_process_options(standard)
        if process_options:
            process_validation = DataValidation(
                type="list",
                formula1='"' + ",".join(process_options) + '"',
                allow_blank=False,
            )
            sheet.add_data_validation(process_validation)
            process_validation.add(sheet.cell(row=row_of[gb.FIELD_WASHING_PROCESS], column=2))

        sheet.cell(row=row_of[gb.FIELD_EVALUATION_DATE], column=2).number_format = "yyyy-mm-dd"
        # Authoritative decimal fields plus free-text fields are text cells, so
        # Excel does not silently materialise a numeric cell.
        for label in GB29446_DECIMAL_FIELDS + GB29446_TEXT_FIELDS:
            sheet.cell(row=row_of[label], column=2).number_format = "@"
        sheet.column_dimensions["A"].width = 30
        sheet.column_dimensions["B"].width = 40
        sheet.column_dimensions["C"].width = 62

    def _gb29446_meta(self, sheet, standard: StandardDefinition) -> None:
        self._header(sheet, GB29446_META_HEADERS)
        values = {
            "adapter_id": gb.GB29446_EXCEL_ADAPTER_ID,
            "template_version": gb.GB29446_EXCEL_TEMPLATE_VERSION,
            "standard_id": standard.id,
            "standard_version": standard.version,
            "rule_revision": standard.rule_revision,
        }
        for key in GB29446_META_FIELDS:
            sheet.append([key, values[key]])
        sheet.column_dimensions["A"].width = 24
        sheet.column_dimensions["B"].width = 34

    # -- shared styling ---------------------------------------------------
    @staticmethod
    def _header(sheet, headers: list[str]) -> None:
        sheet.append(headers)
        fill = PatternFill("solid", fgColor="1F4E78")
        for cell in sheet[1]:
            cell.fill = fill
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center")
        sheet.row_dimensions[1].height = 26

    def _instructions(self, sheet) -> None:
        sheet["A1"] = "单位产品能耗对标数据导入模板"
        sheet["A1"].font = Font(size=16, bold=True, color="1F4E78")
        sheet.merge_cells("A1:D1")
        notes = [
            "模板版本和工作表名称不可修改。",
            "直接录入模式填写“实际值”；明细计算模式填写“能源明细”和“产量与分摊”。",
            "适用条件和实际值中的“键”应由软件生成的标准专用模板提供。",
            "正式数值请使用文本格式录入十进制字符串（模板数值输入列已设为文本）；不要使用 XLSX 浮点数值单元格，也不要录入带单位的文本。",
            "direction 只能填写 input 或 output；分摊比例范围为 0~1。",
        ]
        for row, note in enumerate(notes, start=3):
            sheet.cell(row=row, column=1, value=f"{row - 2}. {note}")
        sheet.column_dimensions["A"].width = 90

    def _evaluation_info(self, sheet) -> None:
        self._header(sheet, ["字段", "值", "说明"])
        rows = [
            ("template_version", TEMPLATE_VERSION, "固定值"),
            ("evaluation_date", date.today(), "日期，且不得早于标准实施日期"),
            ("standard_id", "", "标准唯一ID"),
            ("product_id", "", "产品或工序唯一ID"),
            ("input_mode", InputMode.DIRECT.value, "DIRECT 或 DETAIL"),
            ("organization_name", "", "单位名称，可空"),
            ("project_name", "", "项目名称，可空"),
            ("notes", "", "备注，可空"),
        ]
        for item in rows:
            sheet.append(item)
        sheet["B3"].number_format = "yyyy-mm-dd"
        validation = DataValidation(type="list", formula1='"DIRECT,DETAIL"', allow_blank=False)
        sheet.add_data_validation(validation)
        validation.add(sheet["B6"])
        sheet.column_dimensions["A"].width = 26
        sheet.column_dimensions["B"].width = 34
        sheet.column_dimensions["C"].width = 48

    def _generic_inputs(self, sheet) -> None:
        self._header(sheet, ["键", "名称", "值", "单位", "数据来源/备注"])
        for _ in range(20):
            sheet.append(["", "", "", "", ""])
        for row in range(2, 22):
            sheet.cell(row=row, column=3).number_format = "@"
        widths = [28, 34, 20, 18, 48]
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[chr(64 + index)].width = width

    def _energy_lines(self, sheet) -> None:
        self._header(
            sheet,
            ["行ID", "能源名称", "分类键", "方向", "实物量", "实物量单位", "折标系数", "系数单位", "分摊比例", "数据来源/备注"],
        )
        for _ in range(50):
            sheet.append(["", "", "", "input", "", "", "", "", 1, ""])
        for row in range(2, 52):
            for column in (5, 7, 9):
                sheet.cell(row=row, column=column).number_format = "@"
        validation = DataValidation(type="list", formula1='"input,output"', allow_blank=False)
        sheet.add_data_validation(validation)
        validation.add("D2:D51")
        widths = [16, 24, 18, 12, 16, 16, 16, 20, 14, 40]
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[chr(64 + index)].width = width

    def _production_lines(self, sheet) -> None:
        self._header(sheet, ["行ID", "产品名称", "分类键", "产量", "单位", "折算系数", "是否合格", "数据来源/备注"])
        for _ in range(30):
            sheet.append(["", "", "", "", "", 1, "是", ""])
        for row in range(2, 32):
            for column in (4, 6):
                sheet.cell(row=row, column=column).number_format = "@"
        validation = DataValidation(type="list", formula1='"是,否"', allow_blank=False)
        sheet.add_data_validation(validation)
        validation.add("G2:G31")
        widths = [16, 30, 18, 16, 14, 16, 14, 44]
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[chr(64 + index)].width = width
