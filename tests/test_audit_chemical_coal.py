"""由十份标准原文独立取值，覆盖工况、双指标、统计界区和跨级反例。"""

from decimal import Decimal
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import adapter_for, assess
from uebench.domain.models import StandardDefinition


_DEFINITIONS = Path(__file__).resolve().parents[1] / "data" / "definitions"


def _assess(number, group, details):
    standard = StandardDefinition.model_validate_json(
        (_DEFINITIONS / f"gb-{number}.json").read_bytes()
    )
    adapter = adapter_for(standard.id)
    entries = {
        row: {"detail": {key: values.get(key, "") for key, _ in adapter.fields(standard.id, row)}}
        for row, values in details.items()
    }
    return assess(standard, group, entries, confirmed=True, period="2026-10").results


@pytest.mark.parametrize(
    ("number", "row", "source", "values", "actual", "grade"),
    [
        # GB 29445 表1、C.1～C.5，剥采比10、80 m、4000 m属于相应上限。
        ("29445-2025", "surface", "表1、表C.1～C.5",
         dict(net="7500", output="1000", method="3", strip="10", elevation="80",
              transport="4000", capacity="4"), "5.475", "3级"),
        ("29445-2025", "surface", "表1、表C.1～C.5",
         dict(net="7500", output="1000", method="3", strip="10", elevation="80",
              transport="4000.0001", capacity="4"), "5.25", "2级"),
        # GB 29995 表2、式(2)、表C.1，55%跨越修正档，结果跨1/2级。
        ("29995-2024", "semi-coke", "表2、式(2)、表C.1",
         dict(net="9350", output="55", coal="100"), "161", "2级"),
        ("29995-2024", "semi-coke", "表2、式(2)、表C.1",
         dict(net="9350", output="55", coal="100.0001"), "158", "1级"),
        # 真值略低于55%，先除再比较会误进下一档；应扣12而非9。
        ("29995-2024", "semi-coke", "表C.1，55%下邻",
         dict(net="9350", output="55", coal="100.000000000000000000000000001"), "158", "1级"),
        # GB 30180 附录A必须同时扣产品输出与实际外供回收，误漏一项会跨级。
        ("30180-2024", "mto-with-feedstock", "表A.1、式(A.1)",
         dict(energy_in="362000", energy_out="86000", recovery="16000",
              ethylene="35", propylene="65"), "2600", "1级"),
        ("30180-2024", "mto-without-feedstock", "表1、6.1.3～6.1.5、式(1)",
         dict(energy_in="150000", energy_out="30000", recovery="30000",
              ethylene="35", propylene="65"), "900", "1级"),
        ("30180-2024", "synthetic-natural-gas", "表2、式(1)",
         dict(energy_in="145000", energy_out="19000", recovery="16000",
              output="100000"), "1.1", "1级"),
        ("30180-2024", "indirect-liquefaction", "表4、6.2.1.4、6.2.3、式(1)",
         dict(energy_in="250000", energy_out="12400", recovery="17600",
              output="100"), "2200", "2级"),
        # GB 29436 附录E包含合格三种乙二醇及环氧乙烷，空分母不能拿MEG代替。
        ("29436-2023", "ethylene-glycol-ethylene", "表2、式(E.1)",
         dict(energy_in="68620", energy_out="10500", meg="100", deg="50", teg="100",
              eo="20"), "263.8220608261461643213799365", "1级"),
        ("29436-2023", "dimethyl-ether", "表3、6.2.5",
         dict(energy_in="665900", energy_out="15400", methanol="1400000", output="1400"),
         "1144.042857142857142857142857", "3级"),
        # GB 21257 表1、式(A.1)～(A.4)，先折百再分摊。
        ("21257-2024", "caustic-liquid-45", "表1、式(A.1)～(A.4)",
         dict(upstream_net="39600", downstream_net="9600", output="100",
              concentration="48", total_output="180"), "420", "2级"),
        ("21257-2024", "methane-chloride-chloroform", "表3、式(A.11)～(A.12)",
         dict(energy_in="24200", energy_out="1500", conversion="2800",
              methylene_chloride="43", chloroform="57"), "255", "1级"),
        # GB 21343 表3、式(5)、表C.1，两规格不同系数。
        ("21343-2023", "pva-ethylene", "表3、式(5)、表C.1",
         {"energy_in": "180000", "energy_out": "8175", "100-27": "25", "100-60H": "75"},
         "1457.070171719313122747509010", "2级"),
        ("21343-2023", "bdo-allyl", "表4、6.1.2.4、式(1)～(2)",
         dict(energy_in="95000.0001", energy_out="6000", output="100"), "890.000001", "3级"),
        # GB 29140 表1注c、式(2)，日晒盐×1.18，分母计自产碱液折实物量。
        ("29140-2024", "soda-ash-sun-dried-light", "表1注c、式(2)",
         dict(energy_in="20880", energy_out="2000", output="80", to_heavy="20"),
         "188.8", "2级"),
        ("29140-2024", "soda-ash-sun-dried-heavy", "表1注c、式(4)",
         dict(energy_in="26190", energy_out="2000", output="100"), "241.9", "2级"),
        # GB 29449 表1斜交轮胎无1、2级；等于515仍符合3级。
        ("29449-2024", "bias", "表1、式(1)～(2)",
         dict(energy_in="52900", energy_out="1400", output="100"), "515", "3级"),
        # GB 29438 旧式限值按限定/准入/先进的适用情形分别比较。
        ("29438-2012", "polyoxymethylene-existing", "4.1、式(1)～(2)",
         dict(energy_in="234000", energy_out="14000", output="100"), "2200", "符合限定值"),
        ("29438-2012", "polyoxymethylene-new", "4.2、式(1)～(2)",
         dict(energy_in="234000", energy_out="14000", output="100"), "2200", "未达到准入值"),
        ("29438-2012", "polyoxymethylene-advanced", "4.3、式(1)～(2)",
         dict(energy_in="214000", energy_out="14000", output="100"), "2000", "符合先进值"),
    ],
)
def test_source_route_and_grade(number, row, source, values, actual, grade):
    result, = _assess(number, row, {row: values})
    assert Decimal(result.actual) == Decimal(actual), source
    assert result.grade == grade, source


def test_carbide_keeps_measured_energy_separate_from_calcium_compensation():
    # GB 21343 表1、式(1)～(4)。80t×375/300=100折标吨。
    # 氧化钙实测总钙88.4%取88.5%，电炉305900/100−60=2999。综合不扣补偿。
    output = dict(output="80", gas_yield="375")
    results = _assess("21343-2023", "calcium-carbide", {
        "calcium-carbide-energy": dict(output, energy_in="88400", energy_out="6000"),
        "calcium-carbide-electricity": dict(output, electricity="305900", calcium="88.4"),
    })
    assert [(Decimal(result.actual), result.grade) for result in results] == [
        (Decimal("824"), "3级"), (Decimal("2999"), "1级"),
    ]


def test_high_carbon_ferrochromium_ore_correction_only_affects_electricity():
    # GB 21341 表1及式(1)～(3)。125×60/50=150基准吨。
    # 41.5%矿品位使电耗1级限值减少120。2980.001超过2980，综合恰为800。
    group = "high-carbon-ferrochromium"
    output = dict(output="125", composition="60")
    details = {
        f"{group}-electricity": dict(output, actual="447000.15", ore="41.5", ratio="2.2"),
        f"{group}-comprehensive": dict(output, smelt="99000", carbon="22500", power="9900", recovery="11400"),
    }
    electricity, energy = _assess("21341-2022", group, details)
    assert electricity.grade == "2级"
    assert Decimal(energy.actual) == Decimal("800")
    assert energy.grade == "1级"
    details[f"{group}-electricity"]["ratio"] = "2.1999"
    electricity, energy = _assess("21341-2022", group, details)
    assert [electricity.grade, energy.grade] == ["暂不能判定", "1级"]


def test_charge_ferrochromium_preserves_ore_grade_source_discrepancy():
    group = "charge-ferrochromium"
    output = dict(output="100", composition="50")
    electricity, _ = _assess("21341-2022", group, {
        f"{group}-electricity": dict(output, actual="312000", ore="41", ratio="1.5"),
        f"{group}-comprehensive": dict(output, smelt="70000", carbon="12000", power="5000", recovery="4000"),
    })
    assert Decimal(electricity.actual) == Decimal("3200")
    assert electricity.grade == "1级"
    assert "原文的入炉矿基准品位为Cr₂O₂ 40%" in electricity.basis
    assert "中国标准化研究院解读列为Cr₂O₃ 40%" in electricity.basis
    assert "ECQ-STD-GB21341-005" in electricity.basis


def test_ethylene_based_glycol_requires_full_catalyst_cycle_in_trial_guidance():
    row = "ethylene-glycol-ethylene"
    result, = _assess("29436-2023", row, {row: dict(energy_in="24785", energy_out="1000",
                                                  meg="100", deg="0", teg="0", eo="0")})
    assert Decimal(result.actual) == Decimal("335")
    assert "按完整催化剂使用周期" in result.basis


def test_carbon_black_tail_gas_deducted_only_on_feedstock_metric():
    # GB 29449 表2、表3、式(3)～(4)、A.1～A.2。100t N220及50t N326折162.65t N330。
    shared = dict(N220="100", N326="50", energy_in="58100", energy_out="4388.5")
    excluding, including = _assess("29449-2024", "carbon-black", {
        "carbon-black-excluding-feedstock": shared,
        "carbon-black-including-feedstock": dict(shared, feedstock="259000", tail_gas="19941.5"),
    })
    assert [(Decimal(result.actual), result.grade) for result in (excluding, including)] == [
        (Decimal("330.2274823240086074392868122"), "3级"),
        (Decimal("1800"), "2级"),
    ]


@pytest.mark.parametrize(
    ("row", "capacities", "net", "expected", "grade"),
    [
        # 20t CCl4吸附率30%～35%，80t 60%～65%；加权系数1.164，折标100/1.164。
        ("columnar-without-feedstock", {"spec_01": "20", "spec_07": "80"},
         "120000", "1396.8", "2级"),
        # 50t碘值600～700，50t碘值≥1350；加权系数1.10。
        ("briquetted-with-feedstock", {"spec_01": "50", "spec_15": "50"},
         "400000", "4400", "3级"),
    ],
)
def test_activated_carbon_calculates_annex_b_from_specification_masses(row, capacities, net, expected, grade):
    result, = _assess("29995-2024", row, {row: {"net": net, **capacities}})
    assert Decimal(result.actual) == Decimal(expected)
    assert result.grade == grade


def test_activated_carbon_rejects_two_alternative_production_inputs():
    row = "raw-coal-crushed-without-feedstock"
    with pytest.raises(ValueError, match="择一"):
        _assess("29995-2024", row, {row: dict(net="120000", output="100", spec_07="100")})


@pytest.mark.parametrize(("number", "row", "inputs", "expected"), [
    ("29995-2024", "columnar-without-feedstock", {"net": "130000", "output": "100"}, "1300"),
    ("21257-2024", "pvc-monomer-general", {"upstream_net": "0", "downstream_net": "15000",
                                             "output": "100", "total_output": "150"}, "150"),
])
def test_application_accepts_legacy_valid_detail_keys(number, row, inputs, expected):
    standard = StandardDefinition.model_validate_json((_DEFINITIONS / f"gb-{number}.json").read_bytes())
    record = assess(standard, row, {row: {"detail": inputs}}, confirmed=True)
    result, = record.results
    assert Decimal(result.actual) == Decimal(expected)
    assert result.grade == "1级"
    assert result.input_mode == "detail"


def test_application_rejects_nonzero_legacy_monomer_upstream():
    standard = StandardDefinition.model_validate_json((_DEFINITIONS / "gb-21257-2024.json").read_bytes())
    row = "pvc-monomer-general"
    inputs = dict(upstream_net="1", downstream_net="15000", output="100", total_output="150")
    with pytest.raises(ValueError, match="不能计入氯乙烯生产用能"):
        assess(standard, row, {row: {"detail": inputs}}, confirmed=True)


def test_vcm_production_is_outside_single_monomer_pvc_boundary():
    # GB 21257 6.2.2 d) PVC单体法从氯乙烯进入本生产单元开始。
    row = "pvc-monomer-general"
    values = dict(upstream_net="10000", downstream_net="15000", output="100",
                  total_output="100")
    result, = _assess("21257-2024", row, {row: values})
    assert Decimal(result.actual) == Decimal("150")
    assert result.grade == "1级"
    adapter = adapter_for("gb-21257-2024")
    assert set(dict(adapter.fields("gb-21257-2024", row))) == {"downstream_net", "output"}
    with pytest.raises(ValueError, match="不能计入氯乙烯生产用能"):
        adapter.calculate("gb-21257-2024", row, values)
