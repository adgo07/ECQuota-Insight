from io import BytesIO
from datetime import datetime
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from uebench.application.industry_benchmark import IndustrySnapshot
from uebench.application.management_records import TrialArchive, archive_trial, ledger_period_years, load_ledger, read_trial
from uebench.infrastructure.management_records import export_ledger
from uebench.infrastructure.word_report import WordReportWriter


@pytest.fixture
def snapshot():
    return {
        "format_version": "uebench.industry.2", "standard_id": "gb-21341-2022",
        "standard_number": "GB 21341-2022", "title": "铁合金单位产品能源消耗限额",
        "source_sha256": "a" * 64, "rule_revision": "r1", "calculator_version": "v1",
        "numeric_contract_version": "v1", "numeric_profile_id": "profile",
        "evaluated_at": "2025-12-31", "organization": "=公司", "period": "2025年",
        "results": [{"label": "硅铁", "metric": "电耗", "unit": "kWh/t", "actual": "8000",
                     "limits": ["8050", "8300", "8400"], "grade": "1级", "basis": "表1",
                     "reference": "表1", "inputs": {}}],
    }


@pytest.mark.parametrize("modern", [False, True])
def test_migration_rejects_changed_archived_trial_before_renaming(tmp_path, snapshot, modern):
    from uebench.infrastructure.backup import BackupService, BackupValidationError
    from .test_persistence import setup_database

    paths, database, audit = setup_database(tmp_path)
    service = BackupService(paths, database, audit)
    archive = TrialArchive(paths.root / "trial-records")
    if modern:
        snapshot["calculation_id"] = str(uuid4())
    path = archive.archive(json.dumps(snapshot).encode())
    target = service.create_migration(tmp_path / "迁移.uebackup")
    before = target.read_bytes()
    path.write_bytes(json.dumps({**snapshot, "organization": "另一企业"}).encode())
    assert archive.load()[1]
    with pytest.raises(BackupValidationError, match="试算"):
        service.create_migration(target)
    assert target.read_bytes() == before


def test_archived_trial_remains_available_after_original_removal_and_exports_as_trial(tmp_path, snapshot):
    data = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    archived = tmp_path / "归集"
    source = tmp_path / "企业.json"
    source.write_bytes(data)
    first = archive_trial(archived, source.read_bytes())
    source.unlink()
    assert archive_trial(archived, data) == first
    assert first.read_bytes() == data
    reformatted = json.dumps(snapshot, ensure_ascii=True, indent=4, sort_keys=True).encode("utf-8")
    assert archive_trial(archived, reformatted) == first
    assert list(archived.glob("*.json")) == [first]
    assert first.read_bytes() == data
    # Older software could have archived both representations already.
    (archived / "原文件名.json").write_bytes(reformatted)
    with pytest.raises(ValueError):
        archive_trial(archived, b"{}")
    application = SimpleNamespace(list_ledger_evaluations=list)
    rows, errors = load_ledger(application, archived)
    assert not errors
    assert len(rows) == 1 and rows[0].kind == "试算记录"
    target = tmp_path / "报告.zip"
    assert export_ledger(rows, target, application, WordReportWriter()) == 0
    with ZipFile(target) as archive:
        report, = [name for name in archive.namelist() if name.endswith(".docx")]
        assert report.startswith("SS-") and "-=公司-GB 21341-2022-" in report
        book = load_workbook(BytesIO(archive.read("对标汇总.xlsx")), read_only=True)
        try:
            row = list(book["对标台账"].rows)[1]
            assert row[7].value == report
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


def test_trial_archive_reuses_verified_index_and_keeps_distinct_calculations(tmp_path, snapshot, monkeypatch):
    archive = TrialArchive(tmp_path / "归集")
    snapshot["calculation_id"] = str(uuid4())
    first_payload = json.dumps(snapshot).encode()
    first = archive.archive(first_payload)
    second = archive.archive(json.dumps({**snapshot, "calculation_id": str(uuid4())}).encode())
    assert first != second
    assert archive.archive(json.dumps(snapshot, indent=2).encode()) == first
    assert first.read_bytes() == first_payload

    counts = []
    validate = TrialArchive._validated_entry

    def tracked(data, path):
        counts.append(path)
        return validate(data, path)

    monkeypatch.setattr(TrialArchive, "_validated_entry", staticmethod(tracked))
    rows, errors = archive.load()
    assert len(rows) == 2 and not errors and len(counts) == 2
    assert archive.load() == (rows, errors)
    assert len(counts) == 2
    original_scan = archive._scan
    monkeypatch.setattr(archive, "_scan", lambda: pytest.fail("新试算自动归集不得扫描历史文件"))
    third = archive.archive(json.dumps({**snapshot, "calculation_id": str(uuid4())}).encode())
    monkeypatch.setattr(archive, "_scan", original_scan)
    assert len(archive.load()[0]) == 3
    assert counts[-1] == third and len(counts) == 3
    selected = next(row for row in rows if row.trial_file == first)
    first.write_bytes(json.dumps({**snapshot, "organization": "改写的归集文件"}).encode())
    with pytest.raises(ValueError, match="文件已变化"):
        read_trial(selected)
    second.unlink()
    rows, errors = archive.load()
    assert [row.trial_file for row in rows] == [third]
    assert len(errors) == 1 and first.name in errors[0]


def test_archiving_resaved_v3_preserves_the_first_complete_snapshot(tmp_path, snapshot):
    snapshot["format_version"] = "uebench.industry.3"
    snapshot["results"][0]["basic_inputs"] = {"detail": {"energy": [["10.00", "2.0"]]}}
    data = json.dumps(snapshot).encode()
    archive = TrialArchive(tmp_path)
    first = archive.archive(data)
    resaved = IndustrySnapshot.model_validate_json(data).saved_json().encode()
    assert json.loads(resaved)["format_version"] == "uebench.industry.4"
    assert archive.archive(resaved) == first and first.read_bytes() == data


@pytest.mark.parametrize(("period", "years"), [
    ("2025", (2025, 2025)),
    ("2025年 全年", (2025, 2025)),
    ("2025年度", (2025, 2025)),
    ("2025年下半年", (2025, 2025)),
    ("2025年 7月", (2025, 2025)),
    ("2024年11月1日至2026年2月28日", (2024, 2026)),
    ("2024-11-01 — 2026-02-28", (2024, 2026)),
    ("2024年—2026年", (2024, 2026)),
    ("2024-11至2026-02", (2024, 2026)),
    ("2025年 · 2024-11-01 至 2026-02-28", (2024, 2026)),
    ("2025年 自定义第八生产期", (2025, 2025)),
    ("2026-02-28 至 2024-11-01", None),
    ("历史第三季度", None),
    ("未记录", None),
])
def test_ledger_statistical_periods(period, years):
    assert ledger_period_years(period) == years


def test_ledger_desktop_filters_by_covered_year_and_exports_that_selection(tmp_path, snapshot, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from uebench.ui.management_records import ManagementRecordsDialog

    app = QApplication.instance() or QApplication([])
    archive = TrialArchive(tmp_path / "trial-records")
    for organization, period in (("跨年企业", "2024-12-01 至 2025-01-31"), ("半年企业", "2025年下半年"),
                                  ("旧企业", "历史第三季度")):
        archive.archive(json.dumps({**snapshot, "organization": organization, "period": period,
                                    "evaluated_at": "2026-01-01"}).encode())
    source = tmp_path / "跨年副本.json"
    source.write_text(json.dumps({**snapshot, "organization": "跨年企业", "period": "2024-12-01 至 2025-01-31",
                                  "evaluated_at": "2026-01-01"}, indent=2), encoding="utf-8")
    calls = []

    def list_formal():
        calls.append("list")
        return [SimpleNamespace(organization="正式企业", period="2025年 全年", standard="选煤", status="2级",
                                core_result="8.0 kWh/t", created_at=datetime(2026, 1, 2), evaluation_id="formal-id")]

    application = SimpleNamespace(list_ledger_evaluations=list_formal)
    context = SimpleNamespace(trial_archive=archive, application=application,
                              export_management_records=lambda rows, target, **kw: export_ledger(
                                  rows, target, application, WordReportWriter(), **kw))
    dialog = ManagementRecordsDialog(context, None)
    try:
        assert dialog.year.findData(2026) == -1
        dialog.search.setText("2026")
        assert not dialog.visible_rows and not dialog.export_button.isEnabled()
        dialog.search.clear()
        dialog.year.setCurrentIndex(dialog.year.findData(2025))
        assert {row.organization for row in dialog.visible_rows} == {"正式企业", "跨年企业", "半年企业"}
        dialog.year.setCurrentIndex(dialog.year.findData(0))
        assert [row.organization for row in dialog.visible_rows] == ["旧企业"]
        dialog.year.setCurrentIndex(dialog.year.findData(2024))
        assert dialog.table.model().rowCount() == 1
        dialog.table.selectRow(0)
        assert dialog.view_button.isEnabled()
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(source)], ""))
        dialog.import_trials()
        assert len(list(archive.directory.glob("*.json"))) == 3
        assert calls == ["list"]
        assert [row.organization for row in dialog.visible_rows] == ["跨年企业"]

        target = tmp_path / "年度台账.zip"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(target), ""))
        monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
        dialog.export_button.click()
        with ZipFile(target) as bundle:
            assert any(name.startswith("SS-") and "-跨年企业-" in name for name in bundle.namelist())
            workbook = load_workbook(BytesIO(bundle.read("对标汇总.xlsx")), read_only=True)
            try:
                info = list(workbook["导出信息"].values)[1]
                assert "2024" in info[2] and info[3] in next(n for n in bundle.namelist() if n.endswith(".docx"))
                assert list(workbook["打印版"].values)[1][-1] == info[3]
                assert list(workbook["按统计期和标准"].values)[1][1::2] == ("2024-12-01 至 2025-01-31", 1)
            finally:
                workbook.close()
    finally:
        dialog.close()
        app.processEvents()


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
