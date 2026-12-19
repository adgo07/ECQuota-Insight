from datetime import date
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from openpyxl import load_workbook

from uebench.application import gb29446
from uebench.application.management_records import LedgerRow
from uebench.application.services import EvaluationService
from uebench.domain.models import EvaluationRequest, InputMode, InputValue, StandardDefinition
from uebench.infrastructure.excel import WorkbookExportService, WorkbookImportService, WorkbookTemplateService
from uebench.infrastructure.management_records import export_ledger

from .test_excel import _in_formal_scope, setup_services


def test_ledger_filters_include_all_records_and_only_available_details(tmp_path):
    rows = [
        LedgerRow("正式评价", "=企业", "2025年", "标准", "1级", "2026-01-01", str(i))
        for i in range(2)
    ]
    target = tmp_path / "汇总.zip"
    assert export_ledger(rows, target, SimpleNamespace(get_evaluation=lambda _: None), None) == 2
    with ZipFile(target) as archive:
        workbook = load_workbook(BytesIO(archive.read("对标汇总.xlsx")))
    ledger, details, counts, printable, info = workbook.worksheets
    assert printable.page_setup.fitToWidth == 1 and ledger.page_setup.fitToWidth == 2
    assert printable["B2"].data_type == "s" and info["C2"].value == "全部记录"
    for sheet in workbook:
        assert sheet.title in sheet.oddHeader.center.text
        assert "导出于" in sheet.oddFooter.left.text
        assert "&P" in sheet.oddFooter.right.text and "&N" in sheet.oddFooter.right.text
    assert ledger.freeze_panes == details.freeze_panes == "C2"
    assert ledger.auto_filter.ref == "A1:I3"
    assert details.auto_filter.ref == "A1:J1"
    assert counts.auto_filter.ref == "A1:D2"
    assert counts["D2"].value == 2
    assert "企业" in counts["D1"].comment.text
    assert "试算" in ledger["A1"].comment.text
    assert ledger["B2"].data_type == "s" and ledger["B2"].value == "=企业"
    assert ledger["I3"].alignment.wrap_text and "不存在" in ledger["I3"].value


def test_coal_template_makes_units_and_entry_method_visible(tmp_path):
    path = Path(__file__).resolve().parents[1] / "data/definitions/gb-29446-2019.json"
    standard = StandardDefinition.model_validate(json.loads(path.read_text(encoding="utf-8")))
    workbook = load_workbook(WorkbookTemplateService().create_template(tmp_path / "选煤.xlsx", standard))
    sheet = workbook["评价数据"]
    assert sheet.freeze_panes == "B2"
    assert "暂未开放" in workbook["填写说明"]["A3"].value
    for row, unit in [(8, gb29446.UNIT_ELECTRICITY), (9, gb29446.UNIT_RAW_COAL)]:
        assert sheet[f"B{row}"].number_format == "@"
        assert sheet[f"B{row}"].fill.patternType == "solid"
        assert unit in sheet[f"C{row}"].value and "大于 0" in sheet[f"C{row}"].value
    validations = sheet.data_validations.dataValidation
    assert len(validations) == 3
    assert all(v.showErrorMessage and v.errorStyle == "stop" and "下拉" in v.error for v in validations)


def test_generic_import_locates_formulas_and_error_values(tmp_path, synthetic_catalogue):
    database, audit, _, _ = setup_services(tmp_path)
    try:
        path = WorkbookTemplateService().create_template(tmp_path / "通用模板.xlsx")
        workbook = load_workbook(path)
        info = workbook["评价信息"]
        info["B4"], info["B5"] = "gb-00000-2026", "product"
        info["B7"] = "#N/A"
        workbook["实际值"]["A2"], workbook["实际值"]["C2"] = "actual", "=1+1"
        workbook.save(path)
        report = WorkbookImportService(database, audit).validate(path)
        assert not report.valid and report.request is None
        assert {(issue.sheet, issue.cell) for issue in report.issues} == {("评价信息", "B7"), ("实际值", "C2")}
    finally:
        database.dispose()


def test_record_export_preserves_literal_text_and_precise_snapshot(tmp_path, monkeypatch, synthetic_catalogue):
    database, audit, standards, evaluations = setup_services(tmp_path)
    _in_formal_scope(monkeypatch, "gb-00000-2026")
    actual = "20.000000000000000000001"
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2), standard_id="gb-00000-2026", product_id="product",
        input_mode=InputMode.DIRECT, organization_name="=企业", notes="#N/A",
        inputs={"actual": InputValue(value=actual, unit="kgce/t", source_note="=1+1")},
    )
    try:
        result = EvaluationService(standards, evaluations).evaluate(request)
        path = WorkbookExportService(evaluations, audit).export(result.evaluation_id, tmp_path / "报告.xlsx")
        workbook = load_workbook(path, data_only=False)
        summary, info, inputs = (workbook[name] for name in ("对标结论", "评价信息", "输入数据"))
        assert summary.auto_filter.ref == "A5:N6" and summary.freeze_panes == "A6"
        assert inputs.auto_filter.ref == "A3:I4" and info.auto_filter.ref is None
        for cell, text in [(summary["B6"], actual), (info["B5"], "=企业"), (info["B11"], "#N/A"),
                           (inputs["I4"], "=1+1")]:
            assert cell.data_type == "s" and cell.value == text
    finally:
        database.dispose()
