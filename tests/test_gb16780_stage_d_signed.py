"""按当前签名包执行水泥双入口、边界、持久化与历史报告对照。"""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from decimal import Decimal

import pytest
from docx import Document
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from uebench.application.cement_trial import assess_cement, trial_definition
from uebench.application.gb16780 import APPROVED_RULE_SHA256
from uebench.application.gb29446 import encode_period_notes
from uebench.application.package_reconciliation import ReconciliationAction
from uebench.bootstrap import create_context
from uebench.domain.models import GRADE_LABELS, Grade
from uebench.main import reconcile_standard_package
from uebench.ui.main_window import create_main_window

from .test_gb16780_core import golden_request, put, zero_request
from .test_industry_desktop_flow import _click, qt_application


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "release" / "standard-packages"
PUBLIC_KEY = ROOT / "src" / "uebench" / "resources" / "update_public_key.pem"
CEMENT_ID = "gb-16780-2021"
CEMENT_ENERGY = "cement.comprehensive_energy"


def stage_d_request():
    request = golden_request()
    request.organization_name = "隔离验收多线水泥厂（合成数据）"
    request.notes = encode_period_notes("自定义", "2026年11月（合成）", "", year="2026")
    request.cement_lines[0].line_name = "外购原始明细线"
    for line_id, name, fuel in (
        ("boundary", "双修正恰好三等级限额线", "201917.6"),
        ("above", "双修正超出临界量线", "201917.6002"),
    ):
        line = zero_request().cement_lines[0]
        line.line_id, line.line_name = line_id, name
        put(line, "site.altitude_m", "2000", "m")
        put(line, "site.pressure_pa", "81060", "Pa")
        put(line, "cement.clinker_consumption_t", "1600", "t")
        put(line, "cement.preparation_fuel_kgce", fuel, "kgce")
        request.cement_lines.append(line)
    return request


def _report_text(path):
    doc = Document(path)
    return chr(10).join([p.text for p in doc.paragraphs] + [c.text for table in doc.tables for row in table.rows for c in row.cells])


def _saved_rows(data):
    with sqlite3.connect(data.as_uri() + "?mode=ro", uri=True) as connection:
        return connection.execute(
            "SELECT request_json,result_json,rule_snapshot_json FROM evaluations ORDER BY evaluation_id"
        ).fetchall()


def test_signed_cement_uses_same_r3_for_multiline_trial_formal_and_history(qt_application, tmp_path, monkeypatch):
    data = tmp_path / "signed-db"
    context = create_context(data, public_key_path=PUBLIC_KEY, enforce_standard_library_readiness=True)
    try:
        outcome = reconcile_standard_package(context, PACKAGE)
        pin = json.loads((PACKAGE / "PIN.json").read_text(encoding="utf-8"))
        assert outcome.action == ReconciliationAction.INSTALL and outcome.executed
        assert outcome.installed.package_sha256 == pin["sha256"]
        assert context.application.formal_evaluation_block_message() is None
        definition = context.application.get_published_standard(CEMENT_ID)
        assert definition.rule_revision == 3 and trial_definition(definition) is definition
        request = stage_d_request()

        trial = assess_cement(definition, request)
        assert trial.rule_source == "approved_cement"
        assert trial.rule_revision == APPROVED_RULE_SHA256
        assert context.application.count_evaluations() == 0

        window = create_main_window(context)
        try:
            window.show()
            QApplication.processEvents()
            row = next(idx for idx in range(window.standard_table.rowCount())
                       if window.standard_table.item(idx, 0).data(Qt.ItemDataRole.UserRole) == CEMENT_ID)
            window.standard_table.selectRow(row)
            assert not window.industry_button.isHidden() and window.standard_evaluate_button.isEnabled()
            assert window.open_evaluation_for_standard(CEMENT_ID)
            cement_editor = window.evaluation_editor(CEMENT_ID)
            cement_editor.form.load(request)
            _click(window.calculate_button)
            record_id = window.last_result_id
            assert record_id and context.application.count_evaluations() == 1
            saved_request, saved, saved_rule = context.application.get_evaluation(record_id)
            assert saved.rule_snapshot_sha256 == APPROVED_RULE_SHA256 and saved_rule == definition
            assert len(saved.results) == 15 and not hasattr(saved, "grade")
            assert len(saved_request.cement_lines) == 3
            assert [(item.row_key, Decimal(item.actual), item.grade) for item in trial.results] == [
                (f"{item.line_id}:{item.indicator_id}", item.actual_value, GRADE_LABELS[item.grade])
                for item in saved.results
            ]
            cement = [item for item in saved.results if item.indicator_id == CEMENT_ENERGY]
            assert [(item.actual_value, item.grade) for item in cement] == [
                (Decimal("93.32515"), Grade.LEVEL_3),
                (Decimal("100.9588"), Grade.LEVEL_3),
                (Decimal("100.9588001"), Grade.NOT_QUALIFIED),
            ]
            for source_line, result in zip(saved_request.cement_lines[1:], cement[1:], strict=True):
                assert result.display_values["K"] == Decimal("1.0102")
                assert Decimal(source_line.inputs["cement.clinker_percent"].value) == 80
                assert [(step.value, step.unit) for step in result.calculation_trace
                        if step.expression == "P_shx/P_s×100"] == [(Decimal(80), "%")]
                assert result.corrected_thresholds["LEVEL_3"] == Decimal("100.9588")
            before = _saved_rows(context.paths.database)
            assert len(before) == 1
            first_report = tmp_path / "多线结果.docx"
            monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(first_report), ""))
            notices = []
            monkeypatch.setattr(QMessageBox, "information", lambda _w, title, detail: notices.append((title, detail)))
            monkeypatch.setattr(QMessageBox, "critical", lambda _w, _title, detail: pytest.fail(detail))
            _click(cement_editor.export_word)
            assert notices == [("导出完成", str(first_report))]
            report = _report_text(first_report)
            assert all(fragment in report for fragment in ("93.33", "100.9588", "100.9588001", "未达3级"))
            assert "完整比较值：100.9588 kgce/t；等于3级限额" in report
            assert "完整比较值：100.9588001 kgce/t；高于3级限额" in report
            document = Document(first_report)
            result_tables = [table for table in document.tables if table.cell(0, 0).text == "指标"]
            assert len(result_tables) == 3
            for table in result_tables:
                assert len(table.rows) == 6
                header = table.rows[0]
                assert header._tr.xpath("w:trPr/w:tblHeader")
                assert all(p.paragraph_format.keep_with_next is True
                           for cell in header.cells for p in cell.paragraphs)
                assert all(p.paragraph_format.keep_with_next is False
                           for row in table.rows[1:] for cell in row.cells for p in cell.paragraphs)
            modes = [p for p in document.paragraphs if p.text.startswith("生产模式：")]
            assert len(modes) == 3
            assert all(p.paragraph_format.keep_with_next is True for p in modes)
        finally:
            window.close()
    finally:
        context.database.dispose()

    second_report = tmp_path / "重新启动后的历史报告.docx"
    readback = """
from pathlib import Path
import sys
from uebench.bootstrap import create_context
from uebench.domain.engine import EvaluationEngine

data, key, report = map(Path, sys.argv[1:4])
def forbidden(*args, **kwargs):
    raise AssertionError("历史导出不得执行计算或查询当前规则")
EvaluationEngine.evaluate = forbidden
context = create_context(data, public_key_path=key, enforce_standard_library_readiness=True)
try:
    context.standards.get_published = forbidden
    context.application.export_word_report(sys.argv[4], report)
finally:
    context.database.dispose()
"""
    subprocess.run(
        [sys.executable, "-c", readback, str(data), str(PUBLIC_KEY), str(second_report), record_id],
        cwd=ROOT, check=True, timeout=45, capture_output=True,
    )
    assert _report_text(second_report) == report
    after = _saved_rows(data / "uebench.sqlite3")
    assert before == after
