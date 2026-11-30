"""重放候选映射的独立限额用例，按原公式构造明细计量输入。"""

from decimal import Decimal
import json
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, load_rules, product_groups
from uebench.domain.models import StandardDefinition

ROOT = Path(__file__).resolve().parents[1]
EDITIONS = (
    "21256-2025", "21258-2024", "21341-2022", "21345-2024", "21346-2022", "21347-2023",
    "21350-2023", "25323-2023", "29145-2023", "29435-2012", "29435-2025", "29436-2023",
    "29445-2025", "29447-2022", "29447-2026", "29448-2022", "29995-2024", "30180-2024",
    "31335-2024", "32032-2024", "45247-2025", "45549-2025", "47835-2026",
)


def _coal(number, key, target):
    if number == "29445-2025":
        if key == "underground":
            # 表B.1–B.5，0.16+0.04+0.09+0.17+0.49=0.95。
            return dict(net=target * 100, output=95, mechanization=90, transport=10, gas=2, inflow=600, capacity="0.9")
        return dict(net=target * 10, output=10, method=1, strip=6, elevation=40, transport=2000, capacity=10)
    if number == "29995-2024":
        if key == "semi-coke":
            return dict(net=(target + 3) * 65, output=65, coal=100)
        if key.startswith("activated-coke-"):
            return dict(net=target * 2, output=2)
        # 附录B单档 .80，80 t 折标准产品 100 t。
        return {"net": target * 100, "output": "", **{f"spec_{i:02}": 80 if i == 9 else "" for i in range(1, 16)}}
    if number == "30180-2024":
        numerator = dict(energy_in=target * 10 + 7, energy_out=4, recovery=3)
        if key.startswith(("mto-", "mtp-")):
            return dict(numerator, ethylene=4, propylene=6)
        return dict(numerator, output=10)
    if key == "ethylene-glycol-ethylene":
        # 100×.71+100×.83+100×.878+8.2=250 t。
        return dict(energy_in=target * 250 + 15, energy_out=15, meg=100, deg=100, teg=100, eo="8.2")
    if key == "dimethyl-ether":
        # 1000 kg 甲醇×.6794=679.4 kgce。
        return dict(energy_in=target * 10 - Decimal("664.4"), energy_out=15, methanol=1000, output=10)
    return dict(energy_in=target * 10 + 15, energy_out=15, output=10)


# GB 21341 表1、2和B.1，基准成分、基准入炉矿品位和每百分点修正量。
ALLOYS = {
    "ferrosilicon": (75, 98, 40),
    "high-carbon-ferromanganese-electric": (65, 39, 50),
    "ferromanganese-silicon": (82, 36, 100),
    "low-carbon-ferromanganese-silicon": (87, 38, 100),
    "micro-carbon-ferromanganese": (78, 44, 30),
    "high-carbon-ferrochromium": (50, 40, 80),
    "charge-ferrochromium": (50, 40, 80),
    "medium-low-carbon-ferrochromium": (50, 48, 35),
    "blast-furnace-ferromanganese": (65, 37, 30),
}


def _alloy(key, target):
    product, metric = key.rsplit("-", 1)
    base, ore, step = ALLOYS[product]
    # 实际产量 10 t，成品成分为基准的96%，标准产量9.6 t。
    inputs = dict(output=10, composition=base * Decimal("0.96"))
    tonnes = Decimal("9.6")
    if metric == "comprehensive":
        return dict(inputs, smelt=target * tonnes - 12, carbon=15, power=7, recovery=10)
    values = dict(inputs, ore=ore + 1, actual=(target - step) * tonnes)
    if product == "high-carbon-ferrochromium":
        values["ratio"] = "2.2"
    if product == "charge-ferrochromium":
        values["ratio"] = "1.5"
    return values


def _alumina(key, target):
    if key == "liquid-ac":
        # 电压日扣减 (10+40+25+50)/1000=1/8，电量为 8×目标，铝液 7 t。
        return dict(metered=target * 8, output=7, dc_total=1000, stopped_days=5, stopped_voltage=2,
                    started_cells=2, start_voltage=20, running_days=5, external_voltage=5, corridor_voltage=10)
    if key == "liquid-comprehensive-ac":
        return dict(metered=target * 7 + 25, desulfurization=25, output=7)
    if key == "ingot-comprehensive-ac":
        return dict(liquid=target * 7 - 25, casting=25, output=7)
    if key == "ingot-comprehensive-energy":
        return dict(gross=target * 7, output=7)
    inputs = dict(gross=target * 7 + 6, condensate=3, condensate_factor=2, output=7)
    if key.endswith("-comprehensive"):
        inputs.update(gross=inputs["gross"] - 25, additional=25)
    return inputs


def _iron(key, target):
    controls = dict(heating_months=0, altitude=2000)
    if key.startswith("surface-"):
        # 表A.1–A.4，汽车3 km、无排水，无采暖，修正系数合计1。
        return dict(controls, gross=target * 2 + 1, recovered=1, output=2, transport=1,
                    distance=3, drain_amount=0, drain_height=0)
    if key.startswith("underground-"):
        # 提升500 m、风路2500 m、无排水、无采暖，无高原增量。
        return dict(controls, gross=target * 2 + 1, recovered=1, output=2, lift=500, ventilation=2500,
                    preheated=0, drain_amount=0, drain_height=0)
    # 二段磨矿且无浮选加温；焙烧工序独立贡献30 kgce/t。
    extra = dict(roast=61, roast_recovery=1) if key.startswith("roasting-") else {}
    return dict(controls, gross=(target - (30 if extra else 0)) * 2 + 1, recovered=1, output=2, milling=2,
                flotation_heat=0, mean_temperature="", **extra)


def _remaining(number, key, target, conditions):
    if number == "25323-2023":
        return dict(energy=target * 7, output=7)
    if number == "29145-2023":
        inputs = dict(energy=target * 7 + 2, export=2, output=7)
        # 表C.1 250对应0.89，表C.2 730对应1.70。
        if key.endswith("-tungsten"):
            inputs.update(energy=target * 7 * Decimal("0.89") + 2, concentration_ratio=250)
        elif key.startswith("moly-"):
            inputs.update(energy=target * 7 * Decimal("1.70") + 2, concentration_ratio=730)
        return inputs
    if number == "29435-2012":
        return dict(energy=target * 10 - 1, allocated=1, output=10)
    if number == "29435-2025":
        return dict(energy=target * 7 + 2, export=2, output=7)
    if number.startswith("29447-"):
        if key.startswith("germanium-"):
            return dict(energy=target * 7, output=7)
        if number.endswith("-2022"):
            # 100×.43+50×.25+5×6.88−10 =79.9 kgce。
            return dict(energy=target * 100 - Decimal("79.9"), output=100,
                        trichlorosilane=100, hydrogen=50, silicon_core=5, sold_energy=10)
        return dict(energy=target * 100 - 10, purchased_energy=25, sold_energy=15, output=100)
    if number == "29448-2022":
        tonnes = sum(map(Decimal, conditions.values())) if key.endswith("-mixed") else 3
        return dict(energy=target * tonnes + 7, export=7, output=tonnes)
    if number == "32032-2024":
        if key.startswith("refining-"):
            return dict(energy=target * 110, casting=2, output=100)
        return dict(energy=target * 110, factor_sum="0.10", output=100)
    if number == "47835-2026" and key.endswith("-wafer"):
        fields = {f"{material}_{i}": "" for material, count in (("whole", 5), ("bar_half", 4), ("edge_half", 4))
                  for i in range(1, count + 1)}
        # 0.88+0.92×0.65+1.15+0.372=3.000 百万片。
        return dict(fields, energy=target * 3, whole_2=1, bar_half_2=1, edge_half_4=1, other="0.372")
    if number == "21345-2024":
        # 炉料修正−434、折合产量2，电炉折标(31132+434×2)×.1229=3932.8 kgce。
        return dict(carbon=target * 2 - Decimal("4022.8"), furnace=31132, p2o5="25.5", fe2o3=0, co2=0,
                    other=50, allocated=60, export=20, output="1.9", acid="0.2", chemicals="0.1", imported_mud="0.2")
    return dict(energy=target * 7, output=7)


def _detail(number, key, target, conditions):
    if number in ("29445-2025", "29995-2024", "30180-2024", "29436-2023"):
        return _coal(number, key, target)
    if number == "21341-2022":
        return _alloy(key, target)
    if number == "21346-2022":
        return _alumina(key, target)
    if number == "21347-2023":
        fields = dict(main=target * 7 + 5, auxiliary=10, subsidiary=2, export=17, output=7)
        if key.startswith("silicon-"):
            fields.update(reductant="50.01", total_reductant=100)
        return fields
    if number == "21256-2025":
        # 转炉允许回收折标量大于计入消耗折标量。
        return dict(gross=100 if key == "converter" else target * 2 + 1,
                    recovered=100 - target * 2 if key == "converter" else 1, output=2)
    if number in ("21258-2024", "45247-2025"):
        if key.endswith(".heat"):
            return dict(allocated_coal=target * 7, output=7)
        # 供电 kgce 转 gce，燃气的修正条件中净供电量以 MWh 计。
        quantity = Decimal(conditions.get("outgoing", "100"))
        if "outgoing" in conditions and number == "45247-2025":
            quantity *= 1000
        return dict(allocated_coal=target * quantity / 1000, output=quantity)
    if number == "31335-2024":
        return _iron(key, target)
    if number == "21350-2023":
        return dict(gross=target * 7 - 7, auxiliary=10, subsidiary=2, recovered=5, output=7)
    return _remaining(number, key, target, conditions)


def _criterion(key, number):
    if number == "29435-2012":
        return {"advanced": "先进值", "entry": "准入值", "existing": "限定值"}.get(key.rsplit("-", 1)[-1], "")
    if number in ("21258-2024", "45247-2025") and key.startswith("design."):
        return "2级限额"
    if number == "21258-2024" and key.startswith("existing.hp.") and key.endswith(".power"):
        return "3级限额"
    return ""


@pytest.mark.parametrize("number", EDITIONS)
def test_candidate_mapping_cases_through_each_detail_row(number):
    sid = f"gb-{number}"
    edition_dir = ROOT / "src" / "uebench" / "resources" / "edition_catalogue"
    path = edition_dir / f"{sid}.json"
    if not path.exists():
        path = ROOT / "data" / "definitions" / f"{sid}.json"
    edition = StandardDefinition.model_validate_json(path.read_bytes())
    groups = product_groups(load_rules(edition)[0])
    group_for_row = {row["key"]: key for key, rows in groups.items() for row in rows}
    cases_file = ROOT / "standards" / "mappings" / f"GB{number}" / "cases.json"
    cases = json.loads(cases_file.read_bytes())
    assert set(group_for_row) == {case["row"] for case in cases}
    for case in cases:
        key = case["row"]
        group = group_for_row[key]
        conditions = case.get("conditions", {})
        target = Decimal(case["value"])
        detail = {k: str(value) for k, value in _detail(number, key, target, conditions).items()}
        entries = {row["key"]: {} for row in groups[group]}
        entries[key] = {"detail": detail, "conditions": conditions}
        result = next(r for r in assess(edition, group, entries, confirmed=True).results if r.row_key == key)
        assert result.input_mode == "detail"
        assert result.actual != "—", (key, result.inputs, case)
        assert Decimal(result.actual) == target, (key, result.actual, case)
        expected = case["expected"]
        criterion = _criterion(key, number)
        if criterion:
            grade = ("未达到" if expected == "超过限额" else "符合") + criterion
        elif expected == "超过限额":
            grade = "未达3级"
        else:
            grade = f"{expected}级"
        assert result.grade == grade, (key, result.grade, case)
