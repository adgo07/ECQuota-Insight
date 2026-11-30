"""从候选映射的临界值反推独立计量明细，经过真实试算入口比较。"""
from collections import defaultdict
from decimal import Decimal, localcontext
import json
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import adapter_for, assess, load_rules, product_groups
from uebench.domain.models import StandardDefinition

ROOT = Path(__file__).resolve().parents[1]
NUMBERS = (
    "21257-2024", "21343-2023", "29140-2024", "29449-2024", "29438-2012",
    "21344-2023", "29141-2012", "29141-2024", "30251-2024", "30530-2024",
    "31830-2024", "32051-2024", "40878-2021", "46029-2025", "36889-2025",
)
CRITERIA = {
    "polyoxymethylene-existing": "限定值", "polyoxymethylene-new": "准入值",
    "polyoxymethylene-advanced": "先进值", "isp-enrichment": "提浓工序限额",
}
FIBRE_HALF_DENSITIES = {
    **{f"pet-{route}-{product}": density for route in ("direct", "chip")
       for product, density in (("poy", "136.5"), ("fdy", "83.5"), ("industrial", "555"), ("staple", "0.835"))},
    **{f"{route}-dty-{band}": "83.5" for route in ("pet", "recycled") for band in ("low", "mid", "high")},
    "recycled-poy": "136.5", "recycled-bottle-fdy": "83.5", "recycled-chip-fdy": "83.5",
    "viscose-staple": "0.835", "viscose-modal": "0.835", "viscose-filament": "66.5",
    "pa6-poy": "47.2", "pa6-fdy": "38.9", "pa6-filament-industrial": "555", "pa6-dty": "38.9",
    "spandex": "22.2", "pp-fdy": "83.5", "pp-bcf": "1600",
}


def standard_for(number):
    return StandardDefinition.model_validate_json((ROOT / "data" / "definitions" / f"gb-{number}.json").read_bytes())


def mapped_cases(number):
    return json.loads((ROOT / "standards" / "mappings" / f"GB{number}" / "cases.json").read_text(encoding="utf-8"))


def process_details(number, key, target):
    # 产量和能耗的换算从映射独立选取，使临界值前后的分子均为有限小数。
    if key.startswith("caustic-"):
        pure = {"caustic-liquid-30": 30, "caustic-liquid-45": 45, "caustic-solid": 98}[key]
        return {"output": 100, "concentration": pure, "total_output": 2 * pure,
                "upstream_net": pure * 20, "downstream_net": (target - 10) * pure}
    if key.startswith("pvc-monomer-"):
        return {"output": 10, "downstream_net": target * 10}
    if key.startswith("pvc-"):
        return {"output": 10, "total_output": 40, "upstream_net": 400, "downstream_net": (target - 10) * 10}
    if key.startswith("methane-chloride-"):
        common = {"methylene_chloride": 7, "chloroform": 3, "energy_out": 25}
        if key == "methane-chloride-no-entry":
            return {**common, "energy_in": target * 10 + 25}
        return {**common, "energy_in": target * 10 + 15, "conversion": 10}
    if key == "calcium-carbide-energy":
        return {"output": 10, "gas_yield": 315, "energy_in": target * Decimal("10.5") + 25, "energy_out": 25}
    if key == "calcium-carbide-electricity":
        return {"output": 10, "gas_yield": 315, "calcium": "89.5", "electricity": (target + 30) * Decimal("10.5")}
    if key.startswith("pva-"):
        # 10 t基准品 + 10 t × 1.224 = 22.24 t。
        return {"100-27": 10, "088-50": 10, "energy_in": target * Decimal("22.24") + 25, "energy_out": 25}
    if key.startswith("carbon-black-"):
        # 10 t N330 + 10 t N200 + 2 t气法 = 29 t。两口径共同净折标量取2900。
        common = {"N330": 10, "N200": 10, "natural-gas": 2, "energy_out": 25}
        if key == "carbon-black-excluding-feedstock":
            return {**common, "energy_in": target * 29 + 25}
        return {**common, "energy_in": 2925, "feedstock": (target - 100) * 29 + 200, "tail_gas": 200}
    if number == "29140-2024" and key.endswith("-light"):
        return {"output": 8, "to_heavy": 2, "energy_in": target * 10 + 25, "energy_out": 25}
    return {"output": 10, "energy_in": target * 10 + 25, "energy_out": 25}


def fibre_details(key, target):
    factor = 1
    extras = {}
    if key in FIBRE_HALF_DENSITIES:
        extras["density"] = FIBRE_HALF_DENSITIES[key]
        factor = 2
    elif key == "recycled-staple":
        extras.update(spec="cotton", density="1.11")
        factor = Decimal("1.3")
    elif key == "pva-strong":
        extras["spec"] = "Q-12"
        factor = Decimal("1.25")
    elif key == "pva-soluble":
        extras["spec"] = "SS-2"
        factor = Decimal("4.15")
    use_special = key not in {"bottle-pet", "pp-staple"} and key.startswith(
        ("pet-", "recycled-", "viscose-", "pa6-", "spandex", "pva-", "pp-", "bicomponent-polymer")
    )
    if use_special:
        extras["special"] = 5
    return {"output": 10, "energy": target * (11 if use_special else 10) * factor, **extras}


def remaining_details(number, key, target):
    if number == "21344-2023":
        if key.startswith("ammonia-"):
            # 9.8 t折纯氨水变为10 t液氨，按两条分摊系数计入共用煤及电力各100 kgce。
            return {"aqueous": "9.8", "methanol_equivalent": 10, "joint_coal": 206, "joint_power": 180,
                    "energy": target * 10 - 180, "export": 20}
        if key == "ammonium-bicarbonate":
            return {"output": 8, "agreed": 2, "electricity": target * 10 - 20, "allocated": 20}
        if key.startswith(("urea-", "potassium-")):
            return {"output": 8, "agreed": 2, "energy": target * 10 + 25, "export": 25}
    if number in {"29141-2012", "29141-2024"}:
        if key == "isp-enrichment":
            return {"output": 10, "energy": target * 10}
        if key == "acetic-acid":
            return {"acetic_equivalent": 10, "energy": target * 10 + 50, "export": 50}
        pure = 125 if "-fuming" in key else 50
        output = 8 if pure == 125 else 20
        if key.endswith("-electricity"):
            return {"output": output, "pure": pure, "electricity": target * 10}
        return {"output": output, "pure": pure, "energy": 10_000 + target * 10, "export": 10_000}
    if number == "30251-2024":
        if key == "refinery":
            # 附录D：EC=.352、EW=.03、ESL=.285、EeL=.00075、EQ=.04。
            # ΣCiKi=2，t=1℃时按式（4）手算 Ft=1.065713053858578。
            return {"energy": target * Decimal("2.70775") * Decimal("1.065713053858578") * 100 + 100,
                    "heat": "-100", "feed": 100, "weighted_units": 200, "temperature": 1, "capacity": 5_000_000,
                    "rail": 10, "barge": 10, "tanker": 10, "pipeline": 10, "pipe_length": 10, "wash": 5,
                    "steam": 100, "electricity": 100}
        if key.startswith("polypropylene-"):
            # 附录F：10 t均聚 + 10 t极低熔指无规共聚。
            output = Decimal("24.3") if key.endswith("-gas") else Decimal("24.11")
            return {"homo": 10, "random_very_low": 10, "energy": target * output + 25, "export": 25}
        if key == "po-ethylbenzene":
            return {"output": 6, "co_output": 4, "energy": target * 10 + 25, "export": 25}
        if key == "phthalic-anhydride":
            return {"output": 10, "energy": 10000 + target * 10, "export": 10000}
    if number == "30530-2024":
        # 2 t水解物 + 2 t环体 + 0.4 t线性体 + 10 t外售×0.56 = 10 t；
        # 无监测条件，1 t硅粉与1 t氯甲烷共折107.2 kgce。
        return {"energy": target * 10 - Decimal("107.2"), "silicon": 1, "chloromethane": 1,
                "hydrolysate": 2, "cyclic": 2, "linear": "0.4", "external": 10}
    if number == "31830-2024":
        return {"output": 10, "energy": target * 10 - 25, "auxiliary": 50, "export": 25}
    if number == "32051-2024" and key.startswith("tio2-"):
        return {"output": 10, "energy": target * 10 + 75, "waste_acid": 50, "export": 25}
    if number == "40878-2021":
        return {"output": 10, "energy": target * 10}
    if number == "46029-2025":
        # 0.6794 kgce/kg，与1 t甲醇相乘得679.4 kgce；20 t实物折10 t。
        return {"output": 20, "pure": 50, "methanol": 1, "energy": target * 10 - Decimal("669.4"), "export": 10}
    if number == "36889-2025":
        return fibre_details(key, target)
    return {"output": 10, "energy": target * 10 + 25, "export": 25}


def detail_for(standard_id, number, key, target):
    raw = process_details(number, key, target) if number in NUMBERS[:5] else remaining_details(number, key, target)
    fields = {name for name, _ in adapter_for(standard_id).fields(standard_id, key)}
    assert raw.keys() <= fields, (key, raw.keys() - fields)
    return {name: str(raw.get(name, "")) for name in sorted(fields)}


def expected_grade(number, key, value):
    criterion = CRITERIA.get(key)
    if number == "29141-2012":
        criterion = {"1": "限定值", "2": "准入值", "3": "先进值"}[key.split("-")[-2]]
    if criterion:
        return ("未达到" if value == "超过限额" else "符合") + criterion
    return "未达3级" if value == "超过限额" else value + "级"


@pytest.mark.parametrize("number", NUMBERS)
def test_all_mapped_boundaries_from_metered_details(number):
    standard = standard_for(number)
    groups = product_groups(load_rules(standard)[0])
    mapped = defaultdict(list)
    for case in mapped_cases(number):
        mapped[case["row"]].append(case)
    assert set(mapped) == {row["key"] for rows in groups.values() for row in rows}

    for group, rows in groups.items():
        for row in rows:
            key = row["key"]
            for case in mapped[key]:
                # 防止试算层擅用调用方的 Decimal 上下文。
                with localcontext() as ambient:
                    target = Decimal(case["value"])
                    detail = detail_for(standard.id, number, key, target)
                    entries = {other["key"]: {"value": ""} for other in rows}
                    entries[key] = {"detail": detail, "conditions": case.get("conditions", {})}
                    ambient.prec = 2
                    result = next(value for value in assess(standard, group, entries, confirmed=True).results
                                  if value.row_key == key)
                assert result.input_mode == "detail"
                assert Decimal(result.actual) == target, (number, group, case, detail)
                assert result.grade == expected_grade(number, key, case["expected"]), (number, group, case)


def test_acetic_acid_requires_pure_equivalent_instead_of_legacy_physical_mass():
    standard = standard_for("29141-2024")
    key = "acetic-acid"
    # 100 t且实测质量分数99.5%，折纯99.5 t。6965 kgce / 99.5 t = 70 kgce/t。
    legacy = {"energy": "7000", "export": "35", "output": "100"}
    with pytest.raises(ValueError, match="旧明细记录的是实物产量"):
        assess(standard, key, {key: {"detail": legacy}}, confirmed=True)
    current = {"energy": "7000", "export": "35", "acetic_equivalent": "99.5"}
    result = assess(standard, key, {key: {"detail": current}}, confirmed=True).results[0]
    assert Decimal(result.actual) == Decimal(70) and result.grade == "1级"
    assert result.inputs["同期合格冰醋酸折100%醋酸产量（t）"] == "99.5"


def test_vcm_allocation_retains_standard_operation_order_at_the_threshold():
    # ECQ-STD-GB21257-007：先将1/6计算为28位Decimal，按附录A.2后续步骤分摊和比较。
    standard = standard_for("21257-2024")
    key = "pvc-combined-paste"
    detail = {"upstream_net": "4800", "downstream_net": "100", "output": "1", "total_output": "6"}
    result = assess(standard, key, {key: {"detail": detail}}, confirmed=True).results[0]
    assert result.actual == "900.0000000000000000000000002"
    assert result.grade == "2级"
