"""桌面检索与便携台账摘要共用相同的筛选条件。"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from uebench.application.ledger_query import LedgerEntry, LedgerQuery, ledger_page
from uebench.application.management_records import LedgerRow
from uebench.ui.management_records import ManagementRecordsDialog


def rows():
    return [
        LedgerRow("试算记录", "甲厂", "2024-12-2025-02", "GB 21341-2022 铁合金", grade,
                  "2026-01-01", str(i), Path("企业原始资料.json"))
        for i, grade in enumerate(("未达3级 1 项", "3级 1 项", "超出3级 1 项", "1级 2 项 / 3级 1 项"))
    ]


def test_local_page_preserves_filters_and_omits_local_files():
    entries = [LedgerEntry.index(row) for row in rows()]
    criteria = LedgerQuery.model_validate_json('{"query":"３级", "year":2025}')
    page = ledger_page(entries, criteria, offset=1, limit=1)
    assert page["total"] == 2 and [item["key"] for item in page["items"]] == ["3"]
    assert "企业原始资料" not in json.dumps(page, ensure_ascii=False)
    assert ledger_page(entries, LedgerQuery(query="gb21341 — 2022", year=2024))["total"] == 4
    assert ledger_page(entries, LedgerQuery(year=2026))["total"] == 0
    assert ledger_page(entries, LedgerQuery(kind="正式记录"))["total"] == 0
    assert ledger_page(entries, LedgerQuery(query="未达3级"))["total"] == 1
    assert ledger_page(entries, criteria, offset=2)["items"] == []
    for invalid in ({"year": True}, {"year": -1}, {"kind": "全部"}, {"unknown": 0}):
        with pytest.raises(ValueError):
            LedgerQuery(**invalid)
    with pytest.raises(ValueError):
        ledger_page(entries, criteria, limit=101)


def test_desktop_grade_search_reset_and_enter(monkeypatch):
    app = QApplication.instance() or QApplication([])
    context = SimpleNamespace(application=SimpleNamespace(list_ledger_evaluations=list),
                              trial_archive=SimpleNamespace(load=lambda: (rows(), [])))
    opened = []
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: (opened.append(True) or [], ""))
    dialog = ManagementRecordsDialog(context, None)
    dialog.show()
    try:
        dialog.search.setText("3级")
        QTest.keyClick(dialog.search, Qt.Key_Return)
        app.processEvents()
        assert not opened and [row.key for row in dialog.visible_rows] == ["1", "3"]
        dialog.year.setCurrentIndex(dialog.year.findData(2024))
        dialog.kind.setCurrentIndex(1)
        assert not dialog.export_button.isEnabled() and "没有符合" in dialog.count.text()
        dialog.clear_filters.click()
        assert len(dialog.visible_rows) == 4 and "试算记录 4 条" in dialog.count.text()
        assert not dialog.clear_filters.isEnabled()
    finally:
        dialog.close()


def test_invalid_trial_does_not_echo_enterprise_payload(tmp_path):
    from uebench.application.management_records import TrialArchive

    source = tmp_path / "损坏.json"
    source.write_text('{"organization":"机密企业原始资料"}', encoding="utf8")
    archive = TrialArchive(tmp_path / "归集")
    _, errors = archive.import_files([source])
    assert len(errors) == 1 and "损坏.json" in errors[0] and "原始试算文件" in errors[0]
    assert "机密" not in errors[0] and "organization" not in errors[0]


def test_formal_and_trial_ledger_times_match_local_records():
    from datetime import datetime, timezone
    from uebench.application.management_records import formal_ledger_rows
    from uebench.application.record_time import trial_datetime_text

    utc = datetime(2026, 2, 28, 23, 34, 56)
    expected = utc.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    item = SimpleNamespace(organization="甲", period="2025年", standard="选煤", status="2级",
                           core_result="6.64 kW·h/t", created_at=utc, evaluation_id="a")
    assert formal_ledger_rows([item])[0].recorded == expected
    assert trial_datetime_text("2026-03-01T07:34:56+08:00") == expected
    assert trial_datetime_text("2026-02-28T23:34:56Z") == expected
    for old in ("2025-12-31", "2026-03-01T07:34:56", "历史记录"):
        assert trial_datetime_text(old) == old
