"""按原文另选工况手算的冶金与电力试算回归。"""

from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess
from uebench.domain.models import StandardDefinition


ROOT = Path(__file__).resolve().parents[1]


def _assess(number, group, entries):
    path = ROOT / "data" / "definitions" / f"gb-{number}.json"
    standard = StandardDefinition.model_validate_json(path.read_bytes())
    return assess(standard, group, entries, confirmed=True).results


def _assert_metric(metric, actual, limits, grade):
    assert Decimal(metric.actual) == Decimal(actual)
    assert [Decimal(limit) if limit is not None else None for limit in metric.limits] == [
        Decimal(limit) if limit is not None else None for limit in limits
    ]
    assert metric.grade == grade


def test_gb21346_aluminum_ingot_includes_casting_on_its_own_electricity_metric():
    # 表1与6.2.3、6.2.4。铝液电量 65000 加铸造电量 2000，合格交库 5 t。
    entries = {
        "ingot-comprehensive-ac": {"detail": {"liquid": "65000", "casting": "2000", "output": "5"}},
        "ingot-comprehensive-energy": {"detail": {"gross": "8350", "output": "5"}},
    }
    electricity, energy = _assess("21346-2022", "ingot", entries)
    _assert_metric(electricity, "13400", ("13300", "13400", "13750"), "2级")
    _assert_metric(energy, "1670", ("1670", "1680", "1720"), "1级")
    entries["ingot-comprehensive-ac"]["detail"]["casting"] = "2000.000001"
    assert _assess("21346-2022", "ingot", entries)[0].grade == "3级"


@pytest.mark.parametrize("reductant", ["100.1", "100.00000000000000000000000001"])
def test_gb21347_main_reductant_must_be_strictly_over_half(reductant):
    # 表1与6.2式（1）。木炭需严格过半，(7460 + 120 + 80 − 160)/3 = 2500。
    row = "silicon-charcoal"
    detail = {"main": "7460", "auxiliary": "120", "subsidiary": "80", "export": "160",
              "output": "3", "reductant": reductant, "total_reductant": "200"}
    result, = _assess("21347-2023", row, {row: {"detail": detail}})
    _assert_metric(result, "2500", ("2500", "2800", "3300"), "1级")
    for impossible in ("100", "200.00000000000000000000000001"):
        with pytest.raises(ValueError, match="大于50%"):
            _assess("21347-2023", row, {row: {"detail": detail | {"reductant": impossible}}})


def test_gb21351_forge_deducts_heating_and_preserves_die_average_fire_counts():
    # 表19退火行，无法独立统计的模锻可以采用企业平均1.5火次。
    # (2330 + 90 + 45 − 25 − 130)/3 = 770，2级为650 + 0.5×330 = 815。
    key = "forge-die.annealed"
    detail = {"main": "2330", "auxiliary": "90", "subsidiary": "45", "export": "25",
              "heating": "130", "output": "3"}
    result, = _assess("21351-2023", key, {key: {"detail": detail, "count": "1.5"}})
    _assert_metric(result, "770", ("740", "815", "910"), "2级")
    free = "forge-free.annealed"
    with pytest.raises(ValueError, match="火次.*无效"):
        _assess("21351-2023", free, {free: {"detail": detail, "count": "1.5"}})


def test_gb25324_graphitized_cathode_stages_use_separate_outputs_and_burnoff():
    # 表3及式（C.4）、（C.7）、（C.8）、（C.10）。
    # 成型焙烧 (220+50+0.1×1000+0.06×1000−30)/2=200；石墨化加工 (1375+65)/3=480。
    row = "graphitized-cathode.forming-baking.graphitizing-machining"
    values = {"0.main": "220", "0.auxiliary": "50", "0.output": "2", "0.charged": "2.22",
              "0.discharged": "2.07", "0.tar": "0.05", "0.volatile_factor": "1", "0.filler": "0.10",
              "0.filler_moisture": "20", "0.filler_dust": "0.02", "0.filler_factor": "1", "0.heat": "30",
              "1.main": "1375", "1.auxiliary": "65", "1.output": "3"}
    result, = _assess("25324-2022", row, {row: {"detail": values}})
    _assert_metric(result, "680", ("680", "740", "1060"), "1级")
    values["0.filler_dust"] = "0.08000001"
    with pytest.raises(ValueError, match="烧损量不能为负数"):
        _assess("25324-2022", row, {row: {"detail": values}})


def test_gb21370_graphitization_allocates_only_common_energy_across_types():
    # 表2高功率、式（1）与表B.1。共用折标量 4150/5 + 独立计量工艺电 9540×0.1/2。
    group = "graphitizing-hp"
    entries = {
        group: {"detail": {"shared": "4150", "all_output": "5", "output": "2",
                           "electricity": "9540", "electricity_factor": "0.1"}},
        f"{group}-electricity": {"detail": {"electricity": "9540", "output": "2"}},
    }
    energy, electricity = _assess("21370-2017", group, entries)
    _assert_metric(energy, "1307", ("1140", "1215", "1285"), "未达3级")
    _assert_metric(electricity, "4770", ("4480", "4765", "4970"), "3级")
    entries[group]["detail"]["all_output"] = "1.99"
    assert _assess("21370-2017", group, entries)[0].grade == "暂不能判定"


def test_gb21370_finished_electricity_does_not_claim_graphitization_scope():
    # §6.1.1.5 定义的是石墨化工序电耗。成品电耗表1及既有待决口径见 ECQ-STD-GB21370-003。
    results = _assess("21370-2017", "graphite-uhp", {
        "graphite-uhp": {"detail": {"net": "13560", "output": "4"}},
        "graphite-uhp-electricity": {"detail": {"electricity": "27360", "output": "4"}},
    })
    energy, electricity = results
    _assert_metric(energy, "3390", ("3230", "3425", "3780"), "2级")
    _assert_metric(electricity, "6840", ("6800", "6865", "7260"), "2级")
    assert "6.1.1.5" not in electricity.reference


def test_gb21256_arc_furnace_exactly_seventy_tonnes_gets_level_two():
    # 表5及4.5.2、4.5.4。70 t为大档，优质碳素结构钢+8，铁水比7.5%减6。
    detail = {"gross": "670", "recovered": "10", "output": "10"}
    conditions = {"furnace_tonnes": "70", "hot_metal": "7.5", "steel_type": "2"}
    row = "arc-large"
    result, = _assess("21256-2025", row, {row: {"detail": detail, "conditions": conditions}})
    _assert_metric(result, "66", ("63", "66", "74"), "2级")
    row = "arc-mid"
    conditions["furnace_tonnes"] = "69.9999999"
    result, = _assess("21256-2025", row, {row: {"detail": detail, "conditions": conditions}})
    _assert_metric(result, "66", ("63", None, "74"), "3级")


def test_gb21258_design_circulating_fluidized_bed_uses_its_combination_increment():
    # 表1及表2。超临界600 MW大电网，循环流化床空冷加25，设计供电 285+25=310；供热40.5不调。
    group = "design.sc-600.heating"
    power_key = f"{group}.power"
    entries = {
        power_key: {"detail": {"allocated_coal": "31", "output": "100"},
                    "conditions": {"capacity": "600", "boiler": "2", "air": "1", "large_grid": "1"}},
        f"{group}.heat": {"detail": {"allocated_coal": "121.5", "output": "3"},
                          "conditions": {"capacity": "600"}},
    }
    power, heat = _assess("21258-2024", group, entries)
    _assert_metric(power, "310", (None, "310", None), "符合2级限额")
    _assert_metric(heat, "40.5", (None, "40.5", None), "符合2级限额")
    entries[power_key]["conditions"]["large_grid"] = "0"
    power, heat = _assess("21258-2024", group, entries)
    assert power.grade == "暂不能判定"
    assert heat.grade == "符合2级限额"


@pytest.mark.parametrize("iso_capacity", ["599.99", "599.99999999999999999999999999"])
def test_gb45247_multi_turbine_capacity_below_boundary_uses_lower_class(iso_capacity):
    # 表1脚注b与5.2。两拖一合计不足600 MW，每台不足300 MW；F100空冷准入 232+5=237。
    group = "design.f-100.condensing"
    row = f"{group}.power"
    detail = {"allocated_coal": "23.7", "output": "100"}
    conditions = {"inlet_temp": "1250", "iso_capacity": iso_capacity, "turbines": "2", "air": "1"}
    result, = _assess("45247-2025", group, {row: {"detail": detail, "conditions": conditions}})
    _assert_metric(result, "237", (None, "237", None), "符合2级限额")
    with pytest.raises(ValueError, match="容量或类型档不符"):
        _assess("45247-2025", group, {row: {"detail": detail, "conditions": conditions | {"iso_capacity": "600"}}})


def test_gb45247_existing_wet_cooled_heating_uses_each_extraction_and_mwh_basis():
    # 表2、3、5与式（1）～（5）。温段计 60、30、30 MW·h，直流冷却提升 12 m。
    # 3 MPa用高压段，1.190 MPa用低压段；36、72 GJ与100 MW·h对应热电比0.1、0.2。
    group = "existing.f-300.heating"
    power_key = f"{group}.power"
    classification = {"inlet_temp": "1320", "iso_capacity": "600", "turbines": "2"}
    entries = {
        power_key: {"detail": {"allocated_coal": "14200", "output": "100000"}, "conditions": classification | {
            "moderate_power": "60", "warm_power": "30", "cold_power": "30", "carbon_hydrogen": "3.15",
            "lhv": "50000", "load": "41.1", "starts": "0", "nameplate": "600", "cooling": "1",
            "lift": "12", "pump": "12", "boost": "0", "heat_ratio": "50", "outgoing": "100",
            "extractions": "3:36;1.190:72",
        }},
        f"{group}.heat": {"detail": {"allocated_coal": "4212", "output": "108"},
                          "conditions": classification},
    }
    power, heat = _assess("45247-2025", group, entries)
    assert Decimal(power.actual) == 142
    assert power.grade == "2级"
    # 独立参考以 70 位 Decimal 求和指数泰勒级数，数值误差仅用于验证参考公式。
    expected = ("134.343548130917714448740151244", "142.821539032383395457641228750",
                "148.038764202516122232349584138")
    assert all(abs(Decimal(actual) - Decimal(reference)) < Decimal("1e-22")
               for actual, reference in zip(power.limits, expected, strict=True))
    _assert_metric(heat, "39", ("38", "38.5", "39"), "3级")
    entries[power_key]["conditions"]["extractions"] = "9.000001:36;1.190:72"
    power, heat = _assess("45247-2025", group, entries)
    assert power.grade == "暂不能判定"
    assert heat.grade == "3级"


def test_gb31335_combined_beneficiation_divides_by_milling_heating_and_altitude_factor():
    # 式（2）、（6）和附录C。0.12+0.30+0.25，加1再乘1.10，K=1.837。
    # (6896.9−100)/1000=6.7969 kgce/t，6.7969/1.837=3.70。
    row = "beneficiation-combined"
    values = {"gross": "6896.9", "recovered": "100", "output": "1000", "milling": "4",
              "flotation_heat": "1", "mean_temperature": "12.5", "heating_months": "3.5", "altitude": "3500"}
    result, = _assess("31335-2024", row, {row: {"detail": values}})
    _assert_metric(result, "3.70", ("2.42", "3.70", "5.70"), "2级")
    values["gross"] = "6896.900001"
    assert _assess("31335-2024", row, {row: {"detail": values}})[0].grade == "3级"


def test_gb21350_foil_edge_distinguishes_extrusion_and_hot_roll_limits():
    # 表9薄于0.15 mm才乘1.2，表7含0.15 mm。§7.2.1式（1），(550+42+18−10)/3=200。
    values = {"gross": "550", "auxiliary": "42", "subsidiary": "18", "recovered": "10", "output": "3"}
    context = {"foil": "1", "thickness": "0.15"}
    with localcontext() as ambient:
        ambient.prec = 2
        row = "continuous-extrusion.copper.full"
        result, = _assess("21350-2023", row, {row: {"detail": values, "conditions": context}})
        _assert_metric(result, "200", ("160", "170", "185"), "未达3级")
        thinner = context | {"thickness": "0.149999999"}
        result, = _assess("21350-2023", row, {row: {"detail": values, "conditions": thinner}})
        _assert_metric(result, "200", ("192", "204", "222"), "2级")
        row = "hot-roll.copper.full"
        result, = _assess("21350-2023", row, {row: {"detail": values, "conditions": context}})
        _assert_metric(result, "200", ("228", "240", "324"), "1级")
