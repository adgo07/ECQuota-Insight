from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from uebench.application.management_records import archive_trial, load_ledger
from uebench.infrastructure.management_records import export_ledger
from uebench.infrastructure.word_report import WordReportWriter


def test_archived_trial_remains_available_after_original_removal_and_exports_as_trial(tmp_path):
    snapshot = {
        "format_version": "uebench.industry.2", "standard_id": "gb-21341-2022",
        "standard_number": "GB 21341-2022", "title": "铁合金单位产品能源消耗限额",
        "source_sha256": "a" * 64, "rule_revision": "r1", "calculator_version": "v1",
        "numeric_contract_version": "v1", "numeric_profile_id": "profile",
        "evaluated_at": "2025-12-31", "organization": "=公司", "period": "2025年",
        "results": [{"label": "硅铁", "metric": "电耗", "unit": "kWh/t", "actual": "8000",
                     "limits": ["8050", "8300", "8400"], "grade": "1级", "basis": "表1",
                     "reference": "表1", "inputs": {}}],
    }
    data = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    archived = tmp_path / "归集"
    source = tmp_path / "企业.json"
    source.write_bytes(data)
    first = archive_trial(archived, source.read_bytes())
    source.unlink()
    assert archive_trial(archived, data) == first
    assert first.read_bytes() == data
    (archived / "原文件名.json").write_bytes(data)
    with pytest.raises(ValueError):
        archive_trial(archived, b"{}")
    application = SimpleNamespace(query_evaluations=lambda **kw: SimpleNamespace(items=[], total=0))
    rows, errors = load_ledger(application, archived)
    assert not errors
    assert len(rows) == 1 and rows[0].kind == "试算记录"
    target = tmp_path / "报告.zip"
    assert export_ledger(rows, target, application, WordReportWriter()) == 0
    with ZipFile(target) as archive:
        assert set(archive.namelist()) == {"试算记录-0001.docx", "对标汇总.xlsx"}
        book = load_workbook(BytesIO(archive.read("对标汇总.xlsx")), read_only=True)
        try:
            row = list(book["对标台账"].rows)[1]
            assert row[1].value == "=公司" and row[1].data_type == "s"
            assert row[4].value == "1级 1 项"
            indicator = list(book["分项结果"].values)[1]
            assert indicator[4] == row[6].value == first.stem
            assert indicator[-4:] == ("电耗", "8000", "kWh/t", "1级")
            assert list(book["按统计期和标准"].values)[1] == (
                "试算记录", "2025年", "GB 21341-2022 铁合金单位产品能源消耗限额", 1,
            )
        finally:
            book.close()
    def refuse_report(*args, **kwargs):
        raise ValueError("不能生成报告")

    assert export_ledger(rows, target, application, SimpleNamespace(write_industry=refuse_report)) == 1
    with ZipFile(target) as archive:
        assert archive.namelist() == ["对标汇总.xlsx"]
        workbook = load_workbook(BytesIO(archive.read("对标汇总.xlsx")), read_only=True)
        try:
            assert list(workbook["分项结果"].values)[1][-4:] == ("电耗", "8000", "kWh/t", "1级")
        finally:
            workbook.close()


def test_legacy_cement_register_reads_saved_period():
    from uebench.application.record_query import saved_record_projection
    fixtures = Path(__file__).parent / "fixtures/gb16780/pr36-records"
    for request in fixtures.glob("*-request.json"):
        result = request.with_name(request.name.replace("-request", "-result"))
        summary = saved_record_projection(request.read_text(encoding="utf-8"), result.read_text(encoding="utf-8"))
        assert json.loads(summary)["period"] == "2025年"


def test_ledger_keeps_unexportable_formal_records_in_summary(tmp_path):
    from uebench.application.management_records import LedgerRow

    def fail(record_id):
        raise LookupError("记录损坏")

    row = LedgerRow("正式记录", "甲", "2025", "选煤", "记录损坏", "2025-12-31", "original-id")
    target = tmp_path / "台账.zip"
    assert export_ledger([row], target, SimpleNamespace(get_evaluation=fail), None) == 1
    with ZipFile(target) as archive:
        assert archive.namelist() == ["对标汇总.xlsx"]
        workbook = load_workbook(BytesIO(archive.read("对标汇总.xlsx")), read_only=True)
        try:
            saved = list(workbook["对标台账"].values)[1]
            assert saved[-2:] == (None, "记录损坏")
        finally:
            workbook.close()
