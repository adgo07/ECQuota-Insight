"""离屏核验结果提示、正式保存和历史呈现的边界。"""

from decimal import Decimal, localcontext

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QLabel, QMessageBox
import pytest

from uebench.domain.models import Grade, StandardSelectionMode
from uebench.ui.cement_trial import CementTrialDialog
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from uebench.ui.result_checks import quantity_check

from .test_coke_application import window as coke_window
from .test_gb16780_application import cement_context, state
from .test_gb16780_ui import window as cement_window
from .test_gb29446_evaluate_wiring import _fill_power_coal, qt_app, window as coal_window
from .test_industry_desktop_flow import desktop, qt_application


@pytest.mark.parametrize(("actual", "expected_fragment"), [
    ("12", ""), ("0", ""), ("-0.0000001", ""), ("—", ""),
    ("11999.9999", ""), ("12000", "1000 倍"), ("1e999", "1000 倍"),
    ("-12000", "绝对值"), ("0.01", "千分之一"), ("0.01000001", ""), ("1e-999", "千分之一"),
])
def test_exact_notice_thresholds_in_independent_decimal_context(actual, expected_fragment):
    with localcontext() as context:
        context.prec = 1
        check = quantity_check(actual, ("10", "12", None, "0"), "kgce/t", "核对单位")
    if expected_fragment:
        assert expected_fragment in check and "kgce/t" in check and "核对单位" in check
    else:
        assert check == ""


def test_coal_extreme_input_saves_exact_value_and_normal_exceedance_has_no_notice(coal_window, monkeypatch):
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args: None)
    _fill_power_coal(coal_window)
    coal_window.calculate_button.click()
    application = coal_window.context.application
    _, ordinary, _ = application.get_evaluation(coal_window.last_result_id)
    assert ordinary.results[0].grade is Grade.NOT_QUALIFIED
    coal_editor = coal_window.evaluation_editor("gb-29446-2019")
    assert "数据核对" not in coal_editor.gb29446_explanation.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    coal_editor.gb29446_electricity.setText("1e999")
    coal_editor.gb29446_raw_coal.setText("1")
    coal_window.calculate_button.click()
    explanation = coal_editor.gb29446_explanation.text()
    assert "数据核对" in explanation and "MW·h" in explanation and "原煤量按吨" in explanation
    _, saved, _ = application.get_evaluation(coal_window.last_result_id)
    assert saved.results[0].actual_value == Decimal("1.04e999")
    assert saved.results[0].grade is Grade.NOT_QUALIFIED
    assert all("数据核对" not in warning for warning in saved.results[0].warnings)


def test_coke_checks_kgce_output_tonnes_and_recovered_heat_after_save(coke_window):
    form = coke_window.evaluation_editor("gb-21342-2025").form
    quench = form.choices["quenching_method"]
    quench.setCurrentIndex(quench.findData("dry"))
    form.fields["raw_coal_energy_kgce"].setText("1e9")
    coke_window.calculate_button.click()
    assert coke_window.last_result_id
    output = form.output.toPlainText()
    assert "数据核对" in output and "干全焦产量是否按吨" in output and "回收热量" in output
    _, saved, _ = coke_window.context.application.get_evaluation(coke_window.last_result_id)
    assert saved.results[0].actual_value == Decimal("1e9")
    assert saved.results[0].grade is Grade.NOT_QUALIFIED
    form.fields["coke_energy_kgce"].setText("2e9")
    coke_window.calculate_button.click()
    assert "实际单位能耗为负数，请核查能量统计边界和回收抵扣" in form.output.toPlainText()


def test_cement_line_notice_is_only_in_new_result(cement_window, monkeypatch):
    cement_editor = cement_window.evaluation_editor("gb-16780-2021")
    line = cement_editor.form.lines[0]
    line.fields["cement.preparation_electricity_kwh"].setText("1e12")
    cement_window.calculate_button.click()
    assert state(cement_window.context) == (1, 1)
    content = cement_editor.results.toPlainText()
    assert "数据核对" in content and "本线合格产量是否按吨" in content
    trial = CementTrialDialog(cement_window.current_standard, cement_window.context.word_report_writer, cement_window)
    assert trial.windowTitle().endswith("水泥分线试算")
    trial.form.load(cement_editor.form.collect(StandardSelectionMode.CURRENT))
    opened = []
    monkeypatch.setattr(ResultDialog, "exec", lambda self: opened.append(self))
    trial.run()
    assert opened, trial.error.text()
    assert any("本线合格产量是否按吨" in label.text() for label in opened[0].findChildren(QLabel))
    assert state(cement_window.context) == (1, 1)
    cement_window.view_record(cement_window.last_result_id)
    assert "数据核对" not in cement_window.record_detail_page.result_content.toPlainText()


def test_industry_direct_notice_uses_unit_and_does_not_follow_saved_trial(desktop, monkeypatch):
    from .test_industry_benchmark import fill_trial_identity

    standard = next(item for item in desktop.context.application.list_library_standards() if item.id == "gb-30185-2025")
    dialog = IndustryDialog(standard, desktop.context.word_report_writer, desktop)
    fill_trial_identity(dialog)
    group = "decorative-hot-press"
    dialog.product.setCurrentIndex(dialog.product.findData(group))
    actual, _, _, _ = dialog.editors[group]
    actual.setText("1e9")
    opened = []
    monkeypatch.setattr(ResultDialog, "exec", lambda self: opened.append(self))
    dialog.run()
    assert opened, dialog.error.text()
    current = opened[0]
    item = current.record.results[0]
    assert Decimal(item.actual) == Decimal("1e9") and item.grade == "未达3级"
    labels = [label.text() for label in current.findChildren(QLabel)]
    assert any("数据核对" in label and "kgce/万m²" in label for label in labels)
    historical = ResultDialog(current.record, current.writer)
    assert all("数据核对" not in label.text() for label in historical.findChildren(QLabel))


def test_trial_tab_order_after_product_changes_and_enter_advances_without_calculating(qt_application, monkeypatch):
    from .test_industry_benchmark import fill_trial_identity, standard_for

    dialog = IndustryDialog(standard_for("gb-30185-2025"), None)
    fill_trial_identity(dialog)
    monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
    opened = []
    monkeypatch.setattr(ResultDialog, "exec", lambda self: opened.append(self))
    dialog.show()
    dialog.activateWindow()
    qt_application.processEvents()
    try:
        assert dialog.windowTitle().endswith("指标试算")
        assert dialog.product.accessibleName() == "产品 / 工艺"
        for index in (0, 1, 0):
            dialog.product.setCurrentIndex(index)
            actual, _, detail_switch, _ = next(iter(dialog.editors.values()))
            dialog.period.setFocus()
            disclosure = next(button for button in dialog.scroll.findChildren(QCheckBox)
                              if button.text() == "查看统计口径与依据")
            for editor in (dialog.scroll, disclosure, actual, detail_switch, *dialog.trial_actions):
                QTest.keyClick(qt_application.focusWidget(), Qt.Key.Key_Tab)
                assert qt_application.focusWidget() is editor
        actual.setText("1400")
        actual.setFocus()
        QTest.keyClick(actual, Qt.Key.Key_Return)
        assert not opened
        assert qt_application.focusWidget() is detail_switch
        calculate = dialog.trial_actions[-1]
        calculate.setFocus()
        QTest.keyClick(calculate, Qt.Key.Key_Space)
        assert opened and opened[0].windowTitle() == "指标试算结果"
    finally:
        dialog.close()
