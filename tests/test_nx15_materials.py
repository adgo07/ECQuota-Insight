from decimal import Decimal, ROUND_UP, localcontext

import pytest

from uebench.domain.nx15.materials import calculate, fields, validate_group


def test_ready_mixed_concrete_separates_energy_and_uses_seasonal_output():
    values = {"total": "63.00", "normal_output": "100", "winter_output": "100"}
    assert calculate("gb-36888-2018", "production", values) == Decimal("0.30")
    values["total"] = "388.501"
    assert calculate("gb-36888-2018", "transport", values) > Decimal("1.85")
    with pytest.raises(ValueError, match="保留两位"):
        calculate("gb-36888-2018", "production", values)


def test_ready_mixed_concrete_cannot_use_conflicting_reporting_period_outputs():
    entries = {
        "production": {"detail": {"normal_output": "100", "winter_output": "100"}},
        "transport": {"detail": {"normal_output": "100.0", "winter_output": "100.000"}},
    }
    validate_group("gb-36888-2018", entries)
    entries["transport"]["detail"]["winter_output"] = "100.1"
    with pytest.raises(ValueError, match="相同的常温施工期和冬期施工期产量"):
        validate_group("gb-36888-2018", entries)


def test_cement_product_uses_confirmed_energy_and_matching_output():
    standard_id, row = "gb-38263-2019", "precast-pile"
    assert "冬期煤耗修正" in fields(standard_id, row)[0][1]
    assert calculate(standard_id, row, {"total": "3880", "output": "100"}) == Decimal("38.8")
    with pytest.raises(ValueError, match="产量必须大于0"):
        calculate(standard_id, row, {"total": "3880", "output": "0"})


@pytest.mark.parametrize(("purity", "moisture", "coefficient", "expected"), [
    ("92", "3", "1.00", "40"),
    ("100", "1", "1.00", "40.76"),
    ("70", "30", "0.95", "8.645"),
    ("92", "0", "0.95", "41.819"),
    ("69.50", "2.5", "1.00", "46.07"),
])
def test_gypsum_uses_annex_b_grid_and_outside_range_formula(purity, moisture, coefficient, expected):
    # 117232000 kJ / 29308 kJ/kgce = 4000 kgce, for 100 t of production.
    values = {
        "heat": "117232000", "electricity": "0", "output": "100",
        "type_coefficient": coefficient, "purity_percent": purity, "moisture_percent": moisture,
    }
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.rounding = ROUND_UP
        assert calculate("gb-33654-2017", "gypsum-plaster", values) == Decimal(expected)


def test_gypsum_non_grid_value_requires_confirmed_result():
    with pytest.raises(ValueError, match="非整数百分数格点"):
        calculate("gb-33654-2017", "gypsum-plaster", {
            "heat": "117232000", "electricity": "0", "output": "100",
            "type_coefficient": "1", "purity_percent": "92.5", "moisture_percent": "3",
        })


def test_fused_corundum_uses_electricity_and_sintered_corundum_uses_standard_coal():
    standard_id = "gb-36892-2018"
    assert calculate(standard_id, "brown-fused-alumina", {"electricity": "23000", "output": "10"}) == 2300
    assert calculate(standard_id, "sintered-corundum", {
        "natural_gas": "1000", "other_energy": "585.7", "output": "20",
    }) == 90
    with pytest.raises(TypeError, match="浮点数"):
        calculate(standard_id, "white-fused-alumina", {"electricity": 12000.0, "output": "10"})


def test_wall_materials_plain_scope_and_cellular_glass_use_separate_boundaries():
    materials = {
        "coal": "1000", "electricity": "400", "gas": "300", "oil": "200", "output": "40",
        "hard_material_percent": "0", "altitude_m": "1000", "firing_temperature": "1079.9",
    }
    standard_id = "gb-30526-2019"
    assert calculate(standard_id, "hollow-masonry", materials) == Decimal("47.5")
    assert calculate(standard_id, "glass-internal", {"total": "5400", "output": "10"}) == 540
    assert fields(standard_id, "unmapped-product") == []


@pytest.mark.parametrize(("factor", "value"), [
    ("hard_material_percent", "1"), ("altitude_m", "1000.01"), ("firing_temperature", "1080"),
])
def test_wall_materials_require_an_already_corrected_value_when_correction_applies(factor, value):
    materials = {
        "coal": "1000", "electricity": "400", "gas": "300", "oil": "200", "output": "40",
        "hard_material_percent": "0", "altitude_m": "1000", "firing_temperature": "1070",
    }
    materials[factor] = value
    with pytest.raises(ValueError, match="墙材工况需要修正"):
        calculate("gb-30526-2019", "hollow-masonry", materials)
