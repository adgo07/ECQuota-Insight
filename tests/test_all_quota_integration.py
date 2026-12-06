"""签名库的水泥分线、码头适用性与历史版本补充回归。"""

import json
from datetime import date
from decimal import Decimal, ROUND_UP, localcontext
from pathlib import Path

import pytest
from docx import Document
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel

from uebench.application.industry_benchmark import IndustrySnapshot, assess, evaluate_metric, load_rules
from uebench.application.package_reconciliation import ReconciliationAction
from uebench.bootstrap import create_context
from uebench.domain.models import Grade, StandardDefinition, StandardSelectionMode
from uebench.domain.nx15 import terminal
from uebench.main import reconcile_standard_package
from uebench.ui.cement_trial import CementTrialDialog
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from uebench.ui.main_window import create_main_window

from .support.desktop import _button, _click, _interact_with_modal


ROOT = Path(__file__).resolve().parents[1]
PORT = "gb-31823-2021"


@pytest.fixture
def desktop_context(tmp_path, monkeypatch):
    # 通过产品默认入口载入只读配套目录，同时把数据目录隔离在测试临时路径。
    monkeypatch.setenv("UEBENCH_DATA_DIR", str(tmp_path / "appdata"))
    context = create_context(
        public_key_path=ROOT / "src/uebench/resources/update_public_key.pem",
        enforce_standard_library_readiness=True,
    )
    try:
        outcome = reconcile_standard_package(context, ROOT / "release/standard-packages")
        assert outcome is not None and outcome.action == ReconciliationAction.INSTALL and outcome.executed
        yield context
    finally:
        context.database.dispose()


@pytest.fixture
def desktop(qt_application, desktop_context):
    window = create_main_window(desktop_context.desktop)
    try:
        window.show()
        QApplication.processEvents()
        yield window
    finally:
        window.close()


def _open_standard(window, number):
    _click(window.home_task_buttons["standards"])
    window.standard_search.setText(number)
    table = window.standard_table
    assert table.rowCount() == 1
    first = table.item(0, 0)
    assert first.text() == number
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualItemRect(first).center())
    assert number in window.standard_detail_title.text()
    assert window.industry_button.isVisible() and window.industry_button.isEnabled()


def _set_choice(box, value):
    index = box.findData(value)
    assert index >= 0
    box.setCurrentIndex(index)


def _port():
    return StandardDefinition.model_validate_json((ROOT / "data/definitions/gb-31823-2021.json").read_bytes())


def _fill_port_scope(dialog, key, scope):
    _set_choice(dialog.conditions[key]["scope"], scope)


def test_port_source_limits_and_eligibility_are_checked_in_direct_and_detail():
    standard = _port()
    spec, _ = load_rules(standard)
    rows = {row["key"]: row for row in spec["rows"]}
    cases = json.loads((ROOT / "standards/mappings/GB31823-2021/cases.json").read_bytes())
    assert {case["row"] for case in cases} == set(rows)
    for case in cases:
        grade = evaluate_metric(rows[case["row"]], case["value"], standard_id=standard.id, conditions=case["conditions"])[2]
        expected = case["expected"]
        assert grade == (Grade.NOT_QUALIFIED if expected == "超过限额" else Grade[f"LEVEL_{expected}"])
    for key, scope in (
        ("container", "自动化或非专业集装箱码头"),
        ("bulk-share", "其他类型干散货码头"),
        ("oil", "兼营且原油吞吐量占比≤50%"),
    ):
        for supplied in ({"value": "3"}, {"detail": {}}):
            with pytest.raises(ValueError, match="标准不适用"):
                assess(standard, key, {key: {**supplied, "conditions": {"scope": scope}}}, confirmed=True)
    with pytest.raises(ValueError, match="信息不足"):
        assess(standard, "oil", {"oil": {"value": "0.36"}}, confirmed=True)


@pytest.mark.parametrize(("design", "actual"), [
    ("2", "28"),
    ("2.00000000000000000000000000001", "26.60"),
    ("3", "26.60"),
    ("3.00000001", "25.2"),
    ("4", "25.2"),
    ("4.00000001", "23.80"),
])
def test_container_design_divided_by_actual_throughput_follows_table_2(design, actual):
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.rounding = ROUND_UP
        value = terminal.calculate(PORT, "container", {"handling": "24", "aux": "4", "output": "1", "design": design})
    assert value == Decimal(actual)


def test_port_separate_factors_for_bulk_and_oil():
    bulk = {"handling": "0.74", "aux": "1", "output": "1", "short": "1100", "long": "1300", "cold": "0"}
    assert terminal.calculate(PORT, "bulk-share", {**bulk, "share": "50"}) == Decimal("2.0")
    assert terminal.calculate(PORT, "bulk-share", {**bulk, "share": "49", "handling": "0.7403"}) == Decimal("2.0")
    assert terminal.calculate(PORT, "bulk-direct", {**bulk, "handling": "1", "cold": "1"}) == Decimal("2.185")
    assert terminal.calculate(PORT, "bulk-gantry", {**bulk, "handling": "1", "short": "100", "long": "900"}) == Decimal("2.1")
    assert terminal.calculate(PORT, "bulk-gantry", {**bulk, "handling": "1", "short": "100", "long": "900.0001"}) == Decimal("2.05")
    oil = {"handling": "1", "aux": "0.5", "heating": "2", "output": "5"}
    assert terminal.calculate(PORT, "oil", {**oil, "temp": "0"}) == Decimal("0.7")
    assert terminal.calculate(PORT, "oil", {**oil, "temp": "-0.01"}) == Decimal("0.68")


def test_signed_desktop_opens_port_and_retains_corrected_snapshot(desktop, tmp_path, monkeypatch):
    _open_standard(desktop, "GB 31823-2021")
    path = tmp_path / "码头试算.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args: (str(path), "")))

    def check_trial(dialog):
        from .test_industry_benchmark import fill_trial_identity

        fill_trial_identity(dialog)
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
        _set_choice(dialog.product, "container")
        _, _, use_detail, detail = dialog.editors["container"]
        use_detail.setChecked(True)
        for key, value in {"handling": "24", "aux": "4", "output": "1", "design": "3"}.items():
            detail[key].setText(value)
        _fill_port_scope(dialog, "container", "自动化或非专业集装箱码头")
        dialog.run()
        assert "标准不适用" in dialog.error.text()
        _fill_port_scope(dialog, "container", "非自动化专业集装箱码头")

        def verify(result):
            row = result.record.results[0]
            assert Decimal(row.actual) == Decimal("26.60") and row.grade == "2级"
            assert row.input_mode == "detail" and row.inputs["码头作业类型"] == "非自动化专业集装箱码头"
            _click(_button(result, "保存试算记录"))

        _interact_with_modal(_button(dialog, "计算并查看结果"), ResultDialog, verify)

    _interact_with_modal(desktop.industry_button, IndustryDialog, check_trial)
    snapshot = IndustrySnapshot.model_validate_json(path.read_bytes())
    assert snapshot.standard_id == PORT
    assert snapshot.results[0].row_key == "container"
    assert not desktop.context.application.list_recent_evaluations()


def test_signed_desktop_cement_v12_trial_saves_and_exports_from_history(desktop, tmp_path, monkeypatch):
    _open_standard(desktop, "GB 16780-2021")
    record_path = tmp_path / "水泥试算.json"
    report_path = tmp_path / "水泥试算.docx"
    paths = {"保存试算记录": record_path, "导出试算结果": report_path}
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda _parent, title, *_: (str(paths[title]), "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *_: (str(record_path), "")))

    def check_trial(dialog):
        line = dialog.form.lines[0]
        line.name.setText("甲粉磨站")
        _set_choice(line.mode, "purchased_clinker_grinding")
        line.fields["cement.production_t"].setText("1000")
        line.fields["cement.preparation_electricity_kwh"].setText("29000")
        dialog.run()
        assert "企业名称" in dialog.error.text()
        dialog.form.organization.setText("水泥试算对象")
        dialog.form.year.clear()
        dialog.run()
        assert "统计年度" in dialog.error.text()
        dialog.form.year.setText("2026")
        dialog.form.period.setCurrentText("自定义")
        dialog.form.custom_period.setText("2025年第一季度")
        dialog.run()
        assert "年份与统计年度不一致" in dialog.error.text()
        dialog.form.year.setText("2025")
        dialog.form.custom_period.setText("第一季度")

        def save(result):
            row, = result.record.results
            assert row.label == "甲粉磨站" and Decimal(row.actual) == 29 and row.grade == "2级"
            assert row.row_key.startswith(line.line_id + ":") and row.input_mode == "detail"
            assert "≤" in row.limits_text()
            _click(_button(result, "保存试算记录"))

        _interact_with_modal(_button(dialog, "计算并查看结果"), ResultDialog, save)

        def forbidden(*args, **kwargs):
            pytest.fail("重开水泥试算快照时不得重新运行计算器")

        monkeypatch.setattr("uebench.application.standard_modules.gb16780.EvaluationEngine.evaluate", forbidden)

        def export(result):
            snapshot = IndustrySnapshot.model_validate_json(record_path.read_bytes())
            assert snapshot == result.record
            assert snapshot.format_version == "uebench.industry.4"
            assert snapshot.build_identity is not None
            assert snapshot.group_key == "cement-lines" and snapshot.period == "2025年 第一季度"
            calculation = snapshot.calculation_record
            assert calculation["request"]["notes"] == "核算周期：自定义\n自定义周期：第一季度\n统计年度：2025"
            assert calculation["result"]["rule_revision"] == 3
            assert calculation["result"]["rule_snapshot_sha256"] == snapshot.rule_revision
            assert calculation["result"]["numeric_behavior_version"] == snapshot.numeric_behavior_version
            saved_line = calculation["request"]["cement_lines"][0]
            assert saved_line["inputs"]["cement.production_t"]["value"] == "1000"
            assert "水泥试算对象" in " ".join(label.text() for label in result.findChildren(QLabel))
            assert not result.include_trace.isChecked()
            _click(result.include_trace)
            _click(_button(result, "导出报告（Word）"))

        _interact_with_modal(_button(dialog, "打开已保存试算"), ResultDialog, export)

        legacy = IndustrySnapshot.model_validate_json(record_path.read_bytes())
        legacy.period = "全年"
        legacy.calculation_record["request"]["notes"] = "核算周期：全年"
        record_path.write_text(legacy.model_dump_json(), encoding="utf-8")

        def check_legacy(result):
            assert result.record.period == "全年"
            assert result.record.calculation_record["request"]["notes"] == "核算周期：全年"

        _interact_with_modal(_button(dialog, "打开已保存试算"), ResultDialog, check_legacy)

    _interact_with_modal(desktop.industry_button, CementTrialDialog, check_trial)
    paragraphs = [p.text for p in Document(report_path).paragraphs]
    assert paragraphs[0] == "能耗限额指标试算"
    assert any("甲粉磨站" in p for p in paragraphs)
    assert any("29" in p and "2级" in p for p in paragraphs)
    assert any("≤" in p and "限额" in p for p in paragraphs)
    assert any("数值行为版本" in p for p in paragraphs)
    assert not desktop.context.application.list_recent_evaluations()


def test_catalogue_supplement_keeps_old_and_new_editions_and_checks_obsolete_boundary(desktop):
    application = desktop.context.application
    _click(desktop.home_task_buttons["standards"])
    desktop.standard_search.setText("GB 29435")
    table = desktop.standard_table
    assert {table.item(row, 0).text() for row in range(table.rowCount())} == {"GB 29435-2012", "GB 29435-2025"}
    installed = {item.id for item in application.list_all_standards()}
    for previous, replacement in (("gb-29435-2012", "gb-29435-2025"), ("gb-29447-2022", "gb-29447-2026")):
        standard = application.get_standard(previous)
        assert previous not in installed and standard is not None
        new = application.get_standard(replacement)
        assert new is not None and new.id != standard.id and new.effective_date == standard.obsolete_date
        assert application.get_standard_for_evaluation(previous, date(2025, 1, 1), StandardSelectionMode.CURRENT) is None

    previous = application.get_standard("gb-29435-2012")
    key = "rare-earth-1-existing"
    entries = {key: {"value": "2"}}
    old_period = assess(previous, key, entries, confirmed=True, period="2026年")
    transition = assess(previous, key, entries, confirmed=True, period="2026-12-31至2027-01-01")
    expired = assess(previous, key, entries, confirmed=True, period="2027年")
    assert not old_period.period_note
    assert "跨越" in transition.period_note and "2027-01-01" in transition.period_note
    assert "已到达或晚于" in expired.period_note and "2027-01-01" in expired.period_note
    assert expired.results[0].actual == old_period.results[0].actual == "2"


def test_published_catalogue_draft_shows_legal_and_software_status_separately(desktop, monkeypatch):
    class DisplayDate(date):
        @classmethod
        def today(cls):
            return cls(2022, 11, 1)

    monkeypatch.setattr("uebench.ui.main_window.date", DisplayDate)
    _open_standard(desktop, "GB 40878-2021")
    standard = desktop.context.application.get_standard("gb-40878-2021")
    assert standard.publication_status.value == "draft"
    assert desktop.standard_table.item(0, 2).text() == "当前有效"
    assert desktop.standard_table.item(0, 3).text() == "2022-11-01"
    assert desktop.standard_table.item(0, 4).text().splitlines()[0] == "指标试算"
    assert "标准状态：当前有效" in desktop.standard_metadata.text()
    assert "实施日期：2022-11-01" in desktop.standard_metadata.text()
    assert "独立试算规则" in desktop.standard_confirmation_label.text()
    assert not desktop.standard_evaluate_button.isEnabled()


@pytest.mark.parametrize(("day", "old_state", "new_state"), [
    (date(2026, 12, 31), "当前有效", "尚未实施"),
    (date(2027, 1, 1), "已替代", "当前有效"),
])
def test_library_details_and_filter_follow_the_legal_edition_boundary(desktop, monkeypatch, day, old_state, new_state):
    class DisplayDate(date):
        @classmethod
        def today(cls):
            return day

    monkeypatch.setattr("uebench.ui.main_window.date", DisplayDate)
    _click(desktop.home_task_buttons["standards"])
    table = desktop.standard_table
    for family, previous, replacement in [("29435", "2012", "2025"), ("29447", "2022", "2026")]:
        desktop.standard_search.setText(f"GB {family}")
        desktop.standard_status_filter.setCurrentText("全部标准状态")
        assert table.rowCount() == 2
        expected = {f"GB {family}-{previous}": old_state, f"GB {family}-{replacement}": new_state}
        for row in range(table.rowCount()):
            number = table.item(row, 0)
            state = expected[number.text()]
            assert table.item(row, 2).text().splitlines()[0] == state
            assert "2027-01-01" in table.item(row, 2).text()
            assert table.item(row, 4).text().splitlines()[0] == "指标试算"
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualItemRect(number).center())
            assert number.text() in desktop.standard_detail_title.text()
            assert "标准状态：" + state in desktop.standard_metadata.text()
            assert "替代" in desktop.standard_metadata.text()
            assert not desktop.standard_evaluate_button.isEnabled()
            _click(_button(desktop, "返回标准库"))
        desktop.standard_status_filter.setCurrentText("历史/已替代")
        if old_state == "已替代":
            assert table.rowCount() == 1
            assert table.item(0, 0).text() == f"GB {family}-{previous}"
        else:
            assert table.rowCount() == 0


def test_signed_desktop_excludes_equipment_energy_efficiency(desktop, desktop_context, monkeypatch):
    legacy_id = "gb-47834-2026"
    assert len(desktop_context.standards.list_all()) == 47
    assert desktop_context.standards.get_published(legacy_id) is None
    application = desktop.context.application
    assert len(application.list_all_standards()) == 47
    assert len(application.list_library_standards()) == 65
    assert application.get_standard(legacy_id) is None

    _click(desktop.home_task_buttons["standards"])
    desktop.standard_search.setText("GB 47834-2026")
    assert desktop.standard_table.rowCount() == 0
    assert not desktop.industry_button.isVisible()
    assert not desktop.standard_official_button.isEnabled()

    desktop.standard_search.setText("GB 47835-2026")
    assert desktop.standard_table.rowCount() == 1
    first = desktop.standard_table.item(0, 0)
    assert first.text() == "GB 47835-2026"
    QTest.mouseClick(desktop.standard_table.viewport(), Qt.MouseButton.LeftButton,
                     pos=desktop.standard_table.visualItemRect(first).center())

    def check_silicon_trial(dialog):
        from .test_industry_benchmark import fill_trial_identity

        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
        fill_trial_identity(dialog)
        key = "single-crystal-wafer"
        _set_choice(dialog.product, key)
        _, _, use_detail, detail = dialog.editors[key]
        use_detail.setChecked(True)
        for name, value in {"energy": "17700", "whole_2": "1", "bar_half_2": "1",
                            "edge_half_4": "1", "other": "0.372"}.items():
            detail[name].setText(value)

        def verify(result):
            item = result.record.results[0]
            assert item.input_mode == "detail"
            assert Decimal(item.actual) == Decimal("5900") and item.grade == "1级"

        _interact_with_modal(_button(dialog, "计算并查看结果"), ResultDialog, verify)

    _interact_with_modal(desktop.industry_button, IndustryDialog, check_silicon_trial)
