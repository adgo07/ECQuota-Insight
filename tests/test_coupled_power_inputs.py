"""供电、供热共用数据在直接输入、分项输入和部分出错时也须一致。"""

from decimal import Decimal, ROUND_UP, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import IndustrySnapshot, assess
from uebench.domain.basic_parameters import BasicInput, BasicRecipe, evaluate_basic_with_trace
from uebench.domain.models import StandardDefinition
from uebench.domain.nx15 import power_metals as pm, scale_detail_quantity


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("zero", [0, Decimal("0"), "0"])
def test_coal_zero_is_a_known_fuel_measurement(zero):
    entries = {
        "existing.usc-1000.heating.power": {"conditions": {"sulfur": zero}},
        "existing.usc-1000.heating.heat": {"conditions": {"sulfur": "1"}},
    }
    with pytest.raises(ValueError, match="同一机组的供电和供热指标必须一致"):
        pm.validate_group(pm.COAL_POWER, entries)


def test_gas_power_mwh_conversion_compares_all_input_digits():
    power = {"detail": {"output": "100000.1234567890123456789012345"},
             "conditions": {"outgoing": "100.0001234567890123456789012345"}}
    entries = {"existing.f-300.heating.power": power, "existing.f-300.heating.heat": {}}
    with localcontext() as context:
        context.prec = 3
        context.rounding = ROUND_UP
        _, scale = pm.detail_from_conditions(pm.GAS_POWER, "existing.f-300.heating.power")["output"]
        assert scale_detail_quantity(Decimal(power["conditions"]["outgoing"]), scale) == Decimal(power["detail"]["output"])
        pm.validate_group(pm.GAS_POWER, entries)
        power["detail"]["output"] = "100000.1234567890123456789012"
        with pytest.raises(ValueError, match="净供电量必须一致"):
            pm.validate_group(pm.GAS_POWER, entries)


def test_invalid_heat_subtotal_does_not_bypass_power_consistency_check():
    standard = StandardDefinition.model_validate_json(
        (ROOT / "data/definitions/gb-45247-2025.json").read_bytes()
    )
    group = "existing.f-300.heating"
    classification = {"inlet_temp": "1320", "iso_capacity": "600", "turbines": "2"}
    power = {
        "detail": {"allocated_coal": "14200", "output": "100000"},
        "conditions": classification | {
            "moderate_power": "60", "warm_power": "30", "cold_power": "30", "carbon_hydrogen": "3.15",
            "lhv": "50000", "load": "41.1", "starts": "0", "nameplate": "600", "cooling": "1",
            "lift": "12", "pump": "12", "boost": "0", "heat_ratio": "50", "outgoing": "100",
            "extractions": "3:36;1.190:72",
        },
    }
    heat = {
        "detail": {"allocated_coal": "4212", "output": "108"},
        "conditions": classification,
        "basic_inputs": {"detail": {"allocated_coal": [{"mode": "converted", "quantity": "4212", "unit": "kgce"}]}},
    }
    entries = {f"{group}.power": power, f"{group}.heat": heat}
    result = assess(standard, group, entries)
    assert [r.grade for r in result.results] == ["2级", "暂不能判定"]
    assert "仅接受核定值" in result.results[1].inputs["待补或待核"]
    legacy = result.model_copy(update={"numeric_behavior_version": "industry-benchmark-full-value-v2"})
    saved = IndustrySnapshot.model_validate_json(legacy.saved_json())
    assert saved.numeric_behavior_version == "industry-benchmark-full-value-v2"
    assert saved.results == result.results

    power["conditions"]["outgoing"] = "500"
    with pytest.raises(ValueError, match="净供电量必须一致"):
        assess(standard, group, entries)


def test_basic_trace_uses_the_same_reference_and_calculation_as_the_result():
    values = iter(["125", "250"])
    calculations = []

    def calculate(rows):
        calculations.append(rows)
        return rows[0][0] * rows[0][1]

    recipe = BasicRecipe("special", (BasicInput("电量", "kWh", reference="net"), BasicInput("系数")),
                         "kgce", calculator=calculate)
    result, trace = evaluate_basic_with_trace(recipe, [[None, "0.1"]], source_value=lambda _: next(values))
    assert result == Decimal("12.5")
    assert len(calculations) == 1
    assert "125 kWh（引用）" in trace[0] and "12.5 kgce" in trace[-1]
    assert next(values) == "250"
