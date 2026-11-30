"""由标准表值和原公式手算的冶金、电力、铁矿候选回归。"""

import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, evaluate_metric, load_rules, product_groups
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15 import power_metals as pm


ROOT = Path(__file__).resolve().parents[1]
ZERO_BLEND = {"rare_earth": "0", "vanadium_titanium": "0", "laterite_nickel": "0"}
COAL_FUEL = {"volatility": "10", "ash": "30", "sulfur": "1", "moisture": "20", "lhv": "20000"}
GAS_ISO = {"inlet_temp": "1250", "iso_capacity": "600", "turbines": "2"}
GAS_FACTORS = {
    "moderate_power": "1000", "warm_power": "0", "cold_power": "0", "carbon_hydrogen": "3.15",
    "lhv": "50000", "load": "41.1", "starts": "0", "nameplate": "600",
    "cooling": "1", "lift": "10", "boost": "0",
}


def test_steel_signed_converter_and_eaf_grade_gap():
    actual = pm.calculate(pm.STEEL, "converter", {"gross": "120", "recovered": "400", "output": "10"})
    adjusted = pm.evaluated_limits(pm.STEEL, "converter", list(map(Decimal, ("-30", "-28", "-12"))),
                                  {"scrap": "0", "steel_type": "1"})
    assert actual == Decimal("-28")
    assert adjusted == [Decimal("-29.2"), Decimal("-27.2"), Decimal("-11.2")]
    with pytest.raises(ValueError, match="废钢比修正"):
        pm.evaluated_limits(pm.STEEL, "converter", adjusted, {"scrap": "0.01", "steel_type": "1"})
    # 50 t 入中档。全不锈钢按表基础值加10%，铁水比非零减 0.8×10。
    result = pm.evaluated_limits(pm.STEEL, "arc-mid", [Decimal(61), None, Decimal(72)],
                                 {"furnace_tonnes": "50", "hot_metal": "10", "steel_type": "1"})
    assert result == [Decimal("59.1"), None, Decimal("71.2")]
    with pytest.raises(ValueError, match="容量"):
        pm.evaluated_limits(pm.STEEL, "arc-mid", result,
                            {"furnace_tonnes": "70", "hot_metal": "0", "steel_type": "2"})


def test_steel_sintering_and_blast_sums_and_grade_cap():
    limits = list(map(Decimal, ("43", "46", "52")))
    ores = {"rare_earth": "4", "vanadium_titanium": "5", "laterite_nickel": "10"}
    assert pm.evaluated_limits(pm.STEEL, "sintering", limits, ores) == list(map(Decimal, ("56.6", "59.6", "65.6")))
    thresholds = list(map(Decimal, ("361", "370", "415")))
    # 4×.30 + 5×.45 + 10×.50 + 5×3.61 = 26.50.
    adjusted = pm.evaluated_limits(pm.STEEL, "blast", thresholds, ores | {"ore_grade": "56"})
    assert adjusted == list(map(Decimal, ("387.50", "396.50", "441.50")))
    with pytest.raises(ValueError, match="合计"):
        pm.evaluated_limits(pm.STEEL, "blast", thresholds, ores | {"ore_grade": "62", "rare_earth": "90"})


def test_coal_heat_only_fuel_correction_and_high_pressure_shared_cells():
    row = "existing.hp.heating.heat"
    limits = [Decimal(40), None, Decimal("42.5")]
    conditions = {"capacity": "205"} | COAL_FUEL
    actual = pm.calculate(pm.COAL_POWER, row, {"allocated_coal": "850", "output": "20"})
    assert actual == Decimal("42.5")
    # 表3 Vdaf在10%端点取3.569档。灰/硫/全水分在各自端点均取1。
    assert pm.evaluated_limits(pm.COAL_POWER, row, limits, conditions) == [
        Decimal("40"), None, Decimal("42.72752375")
    ]
    too_low = conditions | {"volatility": "9.99999999"}
    assert pm.evaluated_limits(pm.COAL_POWER, row, limits, too_low)[2] == Decimal("42.95504750")


def test_coal_power_existing_addition_is_inside_multiplier():
    row = "existing.usc-1000.condensing.power"
    limits = [Decimal(268), None, Decimal(283)]
    conditions = COAL_FUEL | {
        "capacity": "1000", "boiler": "1", "cooling": "3", "coldest": "0", "load": "100", "altitude": "2000"
    }
    plain = pm.evaluated_limits(pm.COAL_POWER, row, limits, conditions | {"boiler": "0"})
    corrected = pm.evaluated_limits(pm.COAL_POWER, row, limits, conditions)
    with localcontext() as context:
        context.prec = 46
        assert abs(corrected[0] * 268 - plain[0] * 271) < Decimal("1e-22")
        assert abs(corrected[2] * 283 - plain[2] * 286) < Decimal("1e-22")
    assert corrected[0] > Decimal("280")
    assert pm.calculate(pm.COAL_POWER, row, {"allocated_coal": "310", "output": "1000"}) == Decimal("310")


def test_gas_power_exp_reference_and_exact_grade_boundaries():
    # e^-1 from the alternating series sum(-1)^k/k!. The §5.3.3 multiplier at
    # F=0.411 is 1.538−0.592×(1−e^-1), then apply table 3 at C/H=3.15 and 50000 kJ/kg.
    conditions = GAS_ISO | GAS_FACTORS
    row = {"key": "existing.f-300.condensing.power", "metric": "供电煤耗率", "limits": ["206", "219", "227"]}
    expected = list(map(Decimal, (
        "239.9721810543411815452004357", "255.1160565577704794097033758", "264.4353645598808165570898005"
    )))
    with localcontext() as ambient:
        ambient.prec = 2
        assert pm.evaluated_limits(pm.GAS_POWER, row["key"], list(map(Decimal, row["limits"])), conditions) == expected
        for value, grade in (("239.9721810543411815452004356", Grade.LEVEL_1),
                             ("239.9721810543411815452004357", Grade.LEVEL_1),
                             ("239.9721810543411815452004358", Grade.LEVEL_2)):
            assert evaluate_metric(row, value, standard_id=pm.GAS_POWER, conditions=conditions)[2] == grade
    with pytest.raises(ValueError, match="可插值范围"):
        pm.evaluated_limits(pm.GAS_POWER, row["key"], expected, conditions | {"carbon_hydrogen": "3.3000001"})
    with pytest.raises(ValueError, match="容量或类型档"):
        pm.evaluated_limits(pm.GAS_POWER, row["key"], expected, conditions | {"inlet_temp": "1249.9999"})


@pytest.mark.parametrize("standard_id, outgoing", [(pm.COAL_POWER, "900000"), (pm.GAS_POWER, "900")])
def test_coupled_power_limits_use_same_net_supply_as_measured_detail(standard_id, outgoing):
    kind = "usc-1000" if standard_id == pm.COAL_POWER else "f-300"
    power_key = f"existing.{kind}.heating.power"
    heat_key = f"existing.{kind}.heating.heat"
    end_use = {"conditions": {"outgoing": outgoing}, "detail": {"output": "900000"}}
    entries = {power_key: end_use, heat_key: {}}
    pm.validate_group(standard_id, entries)
    end_use["detail"]["output"] = "900001"
    with pytest.raises(ValueError, match="净供电量必须一致"):
        pm.validate_group(standard_id, entries)


def test_iron_surface_interpolates_both_drain_axes_and_uses_division():
    # K=(1+0.09+0.04+0.08)×1.05=1.2705. Net=1270.5 kgce, ore=1000 t.
    values = {"gross": "1300.5", "recovered": "30", "output": "1000", "transport": "1", "distance": "3.5",
              "heating_months": "3", "altitude": "3000", "drain_amount": "250", "drain_height": "150"}
    assert pm.calculate(pm.IRON_ORE, "surface-medium-plus", values) == 1
    with pytest.raises(ValueError, match="必须大于零"):
        pm.calculate(pm.IRON_ORE, "surface-medium-plus", values | {"output": "0"})


def test_iron_underground_negative_coefficient_and_roast_separate_boundary():
    underground = {"gross": "88", "recovered": "0", "output": "100", "lift": "300", "ventilation": "2500",
                   "preheated": "0", "heating_months": "0", "drain_amount": "200", "drain_height": "400", "altitude": "0"}
    assert pm.calculate(pm.IRON_ORE, "underground-small", underground) == 1
    # 从合计量中分别扣减回收；焙烧40−1，不用K；选别4.25/(1−.15)。
    roast = {"gross": "425", "recovered": "0", "output": "100", "milling": "1", "flotation_heat": "0",
             "mean_temperature": "", "heating_months": "0", "altitude": "0", "roast": "4000", "roast_recovery": "100"}
    assert pm.calculate(pm.IRON_ORE, "roasting-shaft-furnace", roast) == 44


def test_copper_material_process_footnotes_and_net_balance():
    # 表4、表7、表9脚注边界分别为0.8 mm（含）、0.15 mm（含）、0.15 mm（不含）。
    limits = list(map(Decimal, ("34", "37", "41")))
    assert pm.evaluated_limits(pm.COPPER, "extruded-wire.copper.process", limits, {"diameter": "0.8"})[0] == Decimal("81.6")
    assert pm.evaluated_limits(pm.COPPER, "extruded-wire.copper.process", limits, {"diameter": "0.8000001"})[0] == Decimal("61.2")
    assert pm.evaluated_limits(pm.COPPER, "extruded-wire.copper.cast", limits, {}) == limits
    foil = {"foil": "1", "thickness": "0.15"}
    assert pm.evaluated_limits(pm.COPPER, "hot-roll.copper.full", limits, foil)[0] == Decimal("40.8")
    assert pm.evaluated_limits(pm.COPPER, "continuous-extrusion.copper.full", limits, foil) == limits
    with pytest.raises(ValueError, match="多个表2规格修正"):
        pm.evaluated_limits(pm.COPPER, "tube.copper.process", limits, {"diameter": "4", "finned": "0", "extruded": "1"})
    detail = {"gross": "140", "auxiliary": "30", "subsidiary": "50", "recovered": "20", "output": "2"}
    assert pm.calculate(pm.COPPER, "tube.copper.full", detail) == 100
    with pytest.raises(TypeError, match="不允许使用浮点数"):
        pm.calculate(pm.COPPER, "tube.copper.full", detail | {"gross": 140.0})


@pytest.mark.parametrize("standard_id", [pm.STEEL, pm.COAL_POWER, pm.GAS_POWER, pm.IRON_ORE, pm.COPPER])
def test_all_candidate_groups_allow_complete_evaluation(standard_id):
    path = ROOT / "data" / "definitions" / f"{standard_id}.json"
    standard = StandardDefinition.model_validate_json(path.read_bytes())
    spec, _ = load_rules(standard)
    cases_path = ROOT / "standards" / "mappings" / standard_id.upper().replace("GB-", "GB") / "cases.json"
    cases = json.loads(cases_path.read_bytes())
    vectors = {row["key"]: next(case for case in cases if case["row"] == row["key"]) for row in spec["rows"]}
    for group, rows in product_groups(spec).items():
        entries = {row["key"]: {
            "value": vectors[row["key"]]["value"], "conditions": vectors[row["key"]].get("conditions", {})
        } for row in rows}
        result = assess(standard, group, entries, confirmed=True)
        assert len(result.results) == len(rows)
        assert all(entry.grade != "暂不能判定" for entry in result.results)


def test_coupled_power_conditions_compare_equal_long_decimal_values_without_rounding():
    power_key = "existing.usc-1000.heating.power"
    heat_key = "existing.usc-1000.heating.heat"
    capacity = "1000.123456789012345678901234567890"
    other = "1000.123456789012345678901234567891"
    entries = {
        power_key: {"conditions": {"capacity": capacity}},
        heat_key: {"conditions": {"capacity": capacity}},
    }
    pm.validate_group(pm.COAL_POWER, entries)
    entries[heat_key]["conditions"]["capacity"] = other
    with pytest.raises(ValueError, match="同一机组的供电和供热指标必须一致"):
        pm.validate_group(pm.COAL_POWER, entries)
