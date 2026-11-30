from pathlib import Path

import pytest

from uebench.domain.models import StandardDefinition
from uebench.domain.nx15 import construction_products, materials, terminal
from uebench.ui.industry_benchmark import IndustryDialog
from uebench.ui.wheel_safe_combo import WheelSafeComboBox

from .test_industry_desktop_flow import qt_application


DEFINITIONS = Path(__file__).resolve().parents[1] / "data" / "definitions"


def _dialog(standard_id, group):
    standard = StandardDefinition.model_validate_json((DEFINITIONS / f"{standard_id}.json").read_bytes())
    dialog = IndustryDialog(standard, None)
    dialog.product.setCurrentIndex(dialog.product.findData(group))
    return dialog


def test_glass_table_factors_are_choices_and_production_output_is_validated(qt_application):
    dialog = _dialog("gb-21340-2019", "cast-stone")
    group = next(key for key in dialog.groups if key.startswith("auto-flat-"))
    dialog.product.setCurrentIndex(dialog.product.findData(group))
    _, _, switch, detail = dialog.editors[group]
    switch.setChecked(True)
    for key, data in (("kiln_factor", "1.05"), ("fuel_factor", "1.08")):
        assert isinstance(detail[key], WheelSafeComboBox)
        assert detail[key].currentData() is None
        assert detail[key].findData(data) >= 0
    detail["output"].setText("0")
    assert detail["output"].error_label.text()
    conditions = dialog.conditions[group]
    conditions["vehicle_share"].setText("101")
    assert conditions["vehicle_share"].error_label.text()
    conditions["capacity_use"].setText("101")
    assert not conditions["capacity_use"].error_label.text()
    dialog.close()


def test_beer_accepts_series_and_locates_an_invalid_item(qt_application):
    dialog = _dialog("gb-32047-2025", "beer")
    _, _, switch, fields = dialog.editors["beer"]
    switch.setChecked(True)
    fields["wort"].setText("11；22")
    fields["plato"].setText("8;11")
    assert not fields["wort"].error_label.text()
    assert not fields["plato"].error_label.text()
    fields["plato"].setText("8;0")
    assert "2" in fields["plato"].error_label.text()
    dialog.close()


def test_pulp_moisture_requires_a_value_strictly_below_one_hundred(qt_application):
    dialog = _dialog("gb-31825-2024", "pulp-non-deinked")
    _, _, switch, fields = dialog.editors["pulp-non-deinked"]
    switch.setChecked(True)
    fields["moisture"].setText("99.999")
    assert not fields["moisture"].error_label.text()
    fields["moisture"].setText("100")
    assert "低于100%" in fields["moisture"].error_label.text()
    dialog.close()


def test_ready_mixed_concrete_shares_only_the_seasonal_outputs(qt_application):
    dialog = _dialog("gb-36888-2018", "concrete")
    _, _, production_switch, production = dialog.editors["production"]
    _, _, transport_switch, transport = dialog.editors["transport"]
    production_switch.setChecked(True)
    transport_switch.setChecked(True)
    assert production["normal_output"] is transport["normal_output"]
    assert production["winter_output"] is transport["winter_output"]
    assert production["total"] is not transport["total"]
    production["total"].setText("2.3200")
    assert not production["total"].error_label.text()
    production["total"].setText("2.321")
    assert production["total"].error_label.text()
    dialog.close()


def test_inactive_mullite_gas_factor_and_terminal_temperature_may_be_blank(qt_application):
    mullite = _dialog("gb-36891-2018", "sintered-mullite")
    _, _, switch, detail = mullite.editors["sintered-mullite"]
    switch.setChecked(True)
    detail["natural_gas"].setText("0")
    assert detail["gas_factor"].feedback_widget.isHidden()
    gas_free = {"natural_gas": "0", "gas_factor": "", "other_energy": "40", "output": "2"}
    assert construction_products.calculate("gb-36891-2018", "sintered-mullite", gas_free) == 20
    detail["natural_gas"].setText("1")
    assert not detail["gas_factor"].feedback_widget.isHidden()
    with pytest.raises(ValueError, match="天然气折标系数"):
        construction_products.calculate("gb-36891-2018", "sintered-mullite", {**gas_free, "natural_gas": "1"})
    mullite.close()

    port = _dialog("gb-31823-2021", "oil")
    _, _, switch, detail = port.editors["oil"]
    switch.setChecked(True)
    detail["heating"].setText("0")
    assert detail["temp"].feedback_widget.isHidden()
    unheated = {"handling": "2", "aux": "1", "output": "1", "heating": "0", "temp": ""}
    assert terminal.calculate("gb-31823-2021", "oil", unheated) == 3
    detail["heating"].setText("1")
    assert not detail["temp"].feedback_widget.isHidden()
    with pytest.raises(ValueError, match="最冷月平均温度"):
        terminal.calculate("gb-31823-2021", "oil", {**unheated, "heating": "1"})
    port.close()


@pytest.mark.parametrize(("adapter", "standard_id", "row_key", "warning"), [
    (materials, "gb-36892-2018", "brown-fused-alumina", "电熔刚玉"),
    (construction_products, "gb-36891-2018", "fused-mullite", "电熔莫来石"),
    (construction_products, "gb-21340-2019", "tempered-flat-common-4", "钢化玻璃"),
])
def test_zero_electricity_retains_its_value_and_has_a_process_specific_warning(
    adapter, standard_id, row_key, warning,
):
    assert adapter.calculate(standard_id, row_key, {"electricity": "0", "output": "1"}) == 0
    assert warning in adapter.zero_result_warning(standard_id, row_key)
