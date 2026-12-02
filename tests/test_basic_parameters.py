from decimal import Decimal, localcontext
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from uebench.domain.basic_parameters import (
    BasicInput, BasicRecipe, EnergyFactor, describe_basic_rows, evaluate_basic_recipe,
)
from uebench.domain.models import StandardDefinition
from uebench.ui.basic_parameters import BasicParameterControl, _BasicParameterDialog
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from uebench.ui.numeric_feedback import DecimalField
from uebench.ui.wheel_safe_combo import WheelSafeComboBox


def test_decimal_aggregation_ignores_ambient_context_and_presentation_rounding():
    recipe = BasicRecipe("sum_products", (BasicInput("实耗"), BasicInput("系数")), "kgce")
    rows = [["123456789123.123456789", "1.0123456789"], ["0.00009", "0.1"]]
    with localcontext() as context:
        context.prec = 6
        assert evaluate_basic_recipe(recipe, rows) == Decimal("124980946999.6625605515750191")
    with pytest.raises(TypeError, match="不允许使用浮点数"):
        evaluate_basic_recipe(recipe, [[123.5, "1"]])


def test_shared_denominator_uses_saved_manual_value_when_supplied_and_normalizes_once():
    recipe = BasicRecipe("percent", (BasicInput("选定档量", "kg", scale="0.001"),
                                     BasicInput("总量", "t", reference="all")), "%")
    assert evaluate_basic_recipe(recipe, [["1500", None]], source_value=lambda key: "6") == Decimal("25")
    assert evaluate_basic_recipe(recipe, [["1500", "3"]], source_value=lambda key: "6") == Decimal("50")
    with pytest.raises(ValueError, match="关联参数"):
        evaluate_basic_recipe(recipe, [["1500", None]], source_value=lambda key: "")
    with pytest.raises(ValueError, match="分母不能为 0"):
        evaluate_basic_recipe(recipe, [["1500", None]], source_value=lambda key: "0")


def test_energy_lines_keep_coefficient_basis_standard_source_and_deduction_scope():
    electricity = EnergyFactor("电力当量值", "kWh", "0.1229", "适用标准附录")
    recipe = BasicRecipe("energy", (), "tce", energy_factors=(electricity,), allow_deductions=True)
    rows = [
        {"mode": "standard", "quantity": "3", "unit": "MWh", "factor": "电力当量值"},
        {"mode": "custom", "name": "煤", "quantity": "2", "unit": "t", "basis_unit": "kg",
         "coefficient": "0.75", "coefficient_output_unit": "kgce", "source": "实测"},
        {"mode": "converted", "quantity": "100", "unit": "kgce", "deduct": True},
    ]
    assert evaluate_basic_recipe(recipe, rows) == Decimal("1.7687")
    trace = describe_basic_rows(recipe, rows)
    assert "0.1229 kgce/kWh，适用标准附录" in trace[0]
    assert "0.75 kgce/kg，实测" in trace[1]
    assert "扣减" in trace[2]
    with pytest.raises(ValueError, match="只能填计入量"):
        evaluate_basic_recipe(BasicRecipe("energy", (), "tce"), rows[2:])
    with pytest.raises(ValueError, match="无法换算"):
        evaluate_basic_recipe(recipe, [{**rows[1], "unit": "m³"}])


def test_fuel_heat_with_mass_and_volume_conversion_and_no_default_coefficient():
    recipe = BasicRecipe("energy", (), "kJ")
    rows = [
        {"mode": "custom", "quantity": "2", "unit": "t", "basis_unit": "kg",
         "coefficient": "24.5", "coefficient_output_unit": "MJ"},
        {"mode": "custom", "quantity": "1.2", "unit": "万m³", "basis_unit": "m³",
         "coefficient": "35000", "coefficient_output_unit": "kJ"},
    ]
    assert evaluate_basic_recipe(recipe, rows) == Decimal("469000000")
    with pytest.raises(ValueError, match="折算系数"):
        evaluate_basic_recipe(recipe, [{**rows[0], "coefficient": ""}])


def test_choices_match_exactly_and_preserve_business_labels_in_trace():
    recipe = BasicRecipe("special_sum", (BasicInput("类型", choices=(("1", "装置甲"), ("2", "装置乙"))),
                                         BasicInput("原料处理量", "t")), "t",
                         calculator=lambda rows: sum(kind * amount for kind, amount in rows),
                         formula="各行吨数按装置型式系数乘算，再合计")
    assert evaluate_basic_recipe(recipe, [["1", "3"], ["2", "5"]]) == Decimal("13")
    assert "装置乙" in describe_basic_rows(recipe, [["2", "5"]])[0]
    with pytest.raises(ValueError, match="规定值"):
        evaluate_basic_recipe(recipe, [["2.00000000000000000000000001", "5"]])


def test_attached_field_updates_tracks_and_restores_manual_value():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    reference = {"total": "5"}
    editor = DecimalField("占比", maximum=Decimal(100))
    editor.setText("98.3")
    recipe = BasicRecipe("percent", (BasicInput("部分"), BasicInput("合计", reference="total")), "%")
    control = BasicParameterControl(editor, "占比", recipe, source_value=reference.get)
    control.apply_rows([["2", None]])
    assert editor.isReadOnly() and Decimal(editor.text()) == 40
    reference["total"] = "1"
    control.refresh()
    assert editor.text() == "" and "100" in control.check_on_submit()
    reference["total"] = ""
    assert "关联参数" in control.check_on_submit()
    dialog = _BasicParameterDialog("占比", recipe, control.rows(), reference.get, control.validate_value, None)
    dialog.row_editors[0].editors[1].setText("8")
    dialog.apply()
    control.apply_rows(dialog.chosen_rows)
    assert Decimal(editor.text()) == 25 and control.rows() == [["2", "8"]]
    control.apply_rows(None)
    assert not editor.isReadOnly() and editor.text() == "98.3" and control.rows() is None
    app.processEvents()


def test_attached_selector_matches_table_without_nearest_value_fallback():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    editor = WheelSafeComboBox()
    editor.addItem("4", "4")
    editor.addItem("6", "6")
    recipe = BasicRecipe("ratio", (BasicInput("入选量"), BasicInput("精矿量")), "")
    control = BasicParameterControl(editor, "选矿比", recipe)
    control.apply_rows([["12", "2"]])
    assert not editor.isEnabled() and editor.currentData() == "6"
    control.apply_rows([["12.00001", "2"]])
    assert editor.currentIndex() == -1 and "适用表值" in control.check_on_submit()
    control.apply_rows(None)
    assert editor.isEnabled() and editor.currentData() == "4"
    app.processEvents()


def test_energy_dialog_preserves_explicit_heat_and_standard_coefficient_units():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    standard = EnergyFactor("外购热力", "GJ", "1000", "热力口径", output_unit="MJ")
    recipe = BasicRecipe("energy", (), "MJ", energy_factors=(standard,))
    dialog = _BasicParameterDialog("热量", recipe, None, None, lambda _: "", None)
    editor = dialog.row_editors[0]
    editor.custom_unit.setEditText("t")
    editor.basis.setCurrentText("kg")
    editor.numerator.setCurrentText("kJ")
    editor.quantity.setText("2")
    editor.coefficient.setText("25000")
    assert "kJ/kg" in editor.coefficient.accessibleName()
    dialog.add_row({"mode": "standard", "factor": "外购热力", "unit": "GJ", "quantity": "2"})
    dialog.apply()
    assert evaluate_basic_recipe(recipe, dialog.chosen_rows) == Decimal("52000")
    assert dialog.chosen_rows[0]["coefficient_output_unit"] == "kJ"
    assert dialog.chosen_rows[1]["source"] == "热力口径"
    app.processEvents()


def test_keyboard_add_and_remove_energy_row_keeps_focus_in_form():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    dialog = _BasicParameterDialog("热量", BasicRecipe("energy", (), "MJ"), None, None, lambda _: "", None)
    dialog.show()
    dialog.activateWindow()
    app.processEvents()
    try:
        add = next(button for button in dialog.findChildren(QPushButton) if button.text() == "添加一行")
        add.setFocus()
        QTest.keyClick(add, Qt.Key.Key_Space)
        second = dialog.row_editors[1]
        assert app.focusWidget() is second.name
        assert second.remove_button.accessibleName() == "删除第 2 行"
        second.remove_button.setFocus()
        QTest.keyClick(second.remove_button, Qt.Key.Key_Space)
        assert app.focusWidget() is dialog.row_editors[0].name
    finally:
        dialog.close()


def _industry_dialog(sid, group):
    path = Path(__file__).resolve().parents[1] / "data" / "definitions" / f"{sid}.json"
    dialog = IndustryDialog(StandardDefinition.model_validate_json(path.read_bytes()), writer=None)
    dialog.product.setCurrentIndex(0 if group is None else dialog.product.findData(group))
    return dialog


@pytest.mark.parametrize(("sid", "row", "verified", "derivable"), [
    ("gb-21345-2024", "yellow-phosphorus-electric",
     ("carbon", "allocated", "acid", "chemicals", "imported_mud"), ("other", "p2o5")),
    ("gb-21258-2024", None, ("allocated_coal",), ()),
    ("gb-45247-2025", None, ("allocated_coal",), ()),
])
def test_industry_verified_values_have_no_basic_control(sid, row, verified, derivable):
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    dialog = _industry_dialog(sid, row)
    try:
        if row is None:
            condensing = next(group for group in dialog.groups if group.endswith(".condensing"))
            dialog.product.setCurrentIndex(dialog.product.findData(condensing))
            for _, _, _, details in dialog.editors.values():
                assert details["allocated_coal"] in dialog.basic_controls
            heating = next(group for group in dialog.groups if group.endswith(".heating"))
            dialog.product.setCurrentIndex(dialog.product.findData(heating))
        assert dialog.editors
        for _, _, _, details in dialog.editors.values():
            for field in verified:
                assert details[field] not in dialog.basic_controls
            for field in derivable:
                assert details[field] in dialog.basic_controls
    finally:
        dialog.close()
        app.processEvents()


def test_mineral_wool_limits_external_rounding_to_comprehensive_energy():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    dialog = _industry_dialog("gb-30183-2013", "existing")
    try:
        controls = {
            key.partition("--")[0]: details["total"] in dialog.basic_controls
            for key, (_, _, _, details) in dialog.editors.items()
        }
        assert controls == {"comparable-energy": False, "comparable-coke": True}
    finally:
        dialog.close()
        app.processEvents()


def test_industry_link_refreshes_across_mode_switch_and_round_trips_raw_rows(monkeypatch):
    from .test_industry_benchmark import fill_trial_identity

    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    dialog = _industry_dialog("gb-31823-2021", "bulk-share")
    fill_trial_identity(dialog)
    observed = []
    monkeypatch.setattr(ResultDialog, "exec", lambda result: observed.append(result.record))
    try:
        actual, _, switch, details = dialog.editors["bulk-share"]
        dialog.conditions["bulk-share"]["scope"].setCurrentIndex(0)
        switch.setChecked(True)
        for key, value in {"output": "1", "handling": "0.74", "aux": "1", "short": "1100", "long": "1300"}.items():
            details[key].setText(value)
        details["cold"].setCurrentIndex(details["cold"].findData("0"))
        control = dialog.basic_controls[details["share"]]
        raw = [["0.5", None]]
        control.apply_rows(raw)
        assert Decimal(details["share"].text()) == 50
        details["output"].setText("2")
        assert Decimal(details["share"].text()) == 25
        switch.setChecked(False)
        assert not details["share"].text()
        assert control.rows() == raw
        actual.setText("2")
        dialog.run()
        assert not observed[-1].results[0].basic_inputs
        switch.setChecked(True)
        details["output"].setText("1")
        dialog.run()
        trial = observed[-1].results[0]
        assert Decimal(trial.actual) == 2
        assert trial.basic_inputs["detail"]["share"] == raw
    finally:
        dialog.close()
        app.processEvents()


def test_shared_energy_control_survives_switching_between_indicators():
    app = QApplication.instance() or QApplication(["basic-parameters", "-platform", "offscreen"])
    dialog = _industry_dialog("gb-29449-2024", "carbon-black")
    try:
        first, second = list(dialog.editors.values())
        editor = first[3]["energy_in"]
        assert editor is second[3]["energy_in"]
        first[2].setChecked(True)
        control = dialog.basic_controls[editor]
        raw = [{"mode": "converted", "unit": "tce", "quantity": "0.65"}]
        control.apply_rows(raw)
        assert Decimal(editor.text()) == 650
        first[2].setChecked(False)
        assert editor.feedback_widget.isHidden()
        second[2].setChecked(True)
        assert not editor.feedback_widget.isHidden()
        assert Decimal(editor.text()) == 650 and control.rows() == raw
    finally:
        dialog.close()
        app.processEvents()
