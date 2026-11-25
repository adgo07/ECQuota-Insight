"""重金属、矿选和硅材料候选标准试算回归。"""
from __future__ import annotations

import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import adapter_for, assess, evaluate_metric, load_rules
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15 import remaining_metals

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {
    "gb-21345-2024": 1,
    "gb-25323-2023": 64,
    "gb-29145-2023": 6,
    "gb-29435-2012": 93,
    "gb-29435-2025": 62,
    "gb-29447-2022": 5,
    "gb-29447-2026": 6,
    "gb-29448-2022": 6,
    "gb-32032-2024": 16,
    "gb-45549-2025": 7,
    "gb-47835-2026": 2,
}
GRADES = {"1": Grade.LEVEL_1, "2": Grade.LEVEL_2, "3": Grade.LEVEL_3, "超过限额": Grade.NOT_QUALIFIED}


def _standard(sid):
    path = ROOT / "src" / "uebench" / "resources" / "edition_catalogue" / f"{sid}.json"
    if not path.is_file():
        path = ROOT / "data" / "definitions" / f"{sid}.json"
    return StandardDefinition.model_validate_json(path.read_bytes())


@pytest.mark.parametrize("sid,count", sorted(COUNTS.items()))
def test_reference_cases(sid, count):
    spec, revision = load_rules(_standard(sid))
    assert len(revision) == 64
    rows = {row["key"]: row for row in spec["rows"]}
    assert len(rows) == len(spec["rows"]) == count
    adapter = adapter_for(sid)
    assert adapter is remaining_metals
    cases_path = ROOT / "standards" / "mappings" / sid.upper().replace("GB-", "GB") / "cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    assert set(rows) == {case["row"] for case in cases}
    with localcontext() as context:
        context.prec = 2
        for case in cases:
            _, _, grade = evaluate_metric(
                rows[case["row"]], case["value"], standard_id=sid, conditions=case.get("conditions"),
            )
            assert grade is GRADES[case["expected"]], case
    for row in rows.values():
        fields = adapter.fields(sid, row["key"])
        assert fields and len(dict(fields)) == len(fields)


def _assess(sid, key, **entry):
    snapshot = assess(_standard(sid), key, {key: entry}, confirmed=True)
    return snapshot.results[0]


def test_secondary_zinc_uses_adjacent_breakpoints_and_refuses_extrapolation():
    sid = "gb-25323-2023"
    key = "zinc-secondary-oxide"
    detail = {"energy": "4700", "output": "2"}
    result = _assess(sid, key, detail=detail, conditions={"zinc_percent": "6.5"})
    assert result.limits == ["2350.0", "2650.0", "2900.0"]
    assert result.grade == "1级"
    result = _assess(sid, "zinc-secondary-roasted", value="2850.0000001", conditions={"zinc_percent": "9.5"})
    assert [Decimal(value) for value in result.limits] == [Decimal("2162.5"), Decimal("2492.5"), Decimal("2850")]
    assert result.grade == "未达3级"
    with pytest.raises(ValueError, match="超出范围"):
        _assess(sid, key, value="2000", conditions={"zinc_percent": "12.00001"})


def test_concentrate_grade_factor_is_exact_and_roast_has_no_factor():
    sid = "gb-29145-2023"
    result = _assess(
        sid, "black-tungsten",
        detail={"energy": "1100", "export": "20", "output": "2", "concentration_ratio": "280"},
    )
    assert Decimal(result.actual) == Decimal("540")
    with pytest.raises(ValueError, match="未列于附录C"):
        _assess(sid, "black-tungsten",
                detail={"energy": "1100", "export": "20", "output": "2", "concentration_ratio": "279.99"})
    result = _assess(sid, "moly-sabc",
                     detail={"energy": "3400", "export": "0", "output": "1", "concentration_ratio": "730"})
    assert Decimal(result.actual) == Decimal(2000)
    result = _assess(sid, "roast-rotary", detail={"energy": "360", "export": "40", "output": "2"})
    assert result.actual == "160"


def test_rare_earth_2012_criteria_and_2025_equal_limit():
    assert _standard("gb-29435-2012").obsolete_date == _standard("gb-29435-2025").effective_date
    result = _assess("gb-29435-2012", "rare-earth-14-red-entry",
                     detail={"energy": "7.5", "allocated": "1", "output": "10"})
    assert result.actual == "0.85"
    assert result.grade == "符合准入值"
    result = _assess("gb-29435-2012", "rare-earth-14-red-advanced", value="0.85")
    assert result.grade == "未达到先进值"
    result = _assess("gb-29435-2025", "intermediate-alloy-1",
                     detail={"energy": "29.9", "export": "2", "output": "10"})
    assert result.actual == "2.79"
    assert result.limits == ["2.65", "2.79", "2.79"]
    assert result.grade == "2级"


def test_polysilicon_version_specific_adjustment_and_germanium_basis():
    current = "gb-29447-2022"
    future = "gb-29447-2026"
    assert _standard(current).obsolete_date == _standard(future).effective_date
    row = "polysilicon-trichlorosilane"
    result = _assess(current, row, detail={
        "energy": "700", "output": "100", "trichlorosilane": "100", "hydrogen": "50",
        "silicon_core": "5", "sold_energy": "10",
    })
    assert Decimal(result.actual) == Decimal("7.799")
    assert result.grade == "2级"
    result = _assess(future, row,
                     detail={"energy": "490", "output": "100", "purchased_energy": "25", "sold_energy": "15"},
                     conditions={"purchased_core": "0"})
    assert Decimal(result.actual) == Decimal("5.0")
    with pytest.raises(ValueError, match="外购硅芯对3级"):
        _assess(future, row, value="5", conditions={"purchased_core": "1"})
    for sid, wanted in ((current, "1级"), (future, "2级")):
        result = _assess(sid, "germanium-dioxide", detail={"energy": "91", "output": "100"})
        assert result.grade == wanted


def test_titanium_type_mix_weights_equal_level_limits():
    sid = "gb-29448-2022"
    detail = {"energy": "6400", "export": "100", "output": "3"}
    result = _assess(sid, "ingot-mixed", value="727", conditions={"output_base": "2", "output_other": "1"})
    assert Decimal(result.limits[1]) == Decimal("623.3333333333333333333333333")
    assert result.grade == "3级"
    with pytest.raises(ValueError, match="合计一致"):
        _assess(sid, "ingot-mixed", detail=detail, conditions={"output_base": "1", "output_other": "1"})


def test_gold_uses_explicit_two_decimal_rounding_after_formula():
    sid = "gb-32032-2024"
    result = _assess(sid, "mining-underground-medium",
                     detail={"energy": "1122.55", "output": "100", "factor_sum": "0.10"})
    assert result.actual == "10.20"
    assert result.grade == "2级"
    assert result.numeric_subprofile == "GB32032_GBT8170_2DP_HALF_EVEN"
    assert Decimal(result.inputs["修约前数值"]) == Decimal("10.205")
    assert _assess(sid, "mining-underground-medium", value="10.2050001").actual == "10.21"
    result = _assess(sid, "refining-chemistry", detail={"energy": "533.5", "output": "100", "casting": "2"})
    assert result.actual == "4.85"


def test_graphite_fluorite_and_wafer_production_boundaries():
    result = _assess("gb-45549-2025", "fluorite-two-stage", detail={"energy": "2500", "output": "100"})
    assert result.grade == "2级"
    sid, row = "gb-47835-2026", "single-crystal-wafer"
    detail = dict.fromkeys(dict(remaining_metals.fields(sid, row)), "")
    # 0.88 + 0.92 × 0.65 + 1.15 + 0.372 = 3.000 百万片
    detail.update(energy="17700", whole_2="1", bar_half_2="1", edge_half_4="1", other="0.372")
    result = _assess(sid, row, detail=detail)
    assert Decimal(result.actual) == Decimal(5900)
    assert result.grade == "1级"


def test_yellow_phosphorus_electricity_and_recovered_output():
    sid, key = "gb-21345-2024", "yellow-phosphorus-electric"
    detail = {
        "carbon": "200", "furnace": "39132", "p2o5": "25.5", "fe2o3": "0", "co2": "0",
        "other": "50", "allocated": "60", "export": "20", "output": "1.9", "acid": "0.2",
        "chemicals": "0.1", "imported_mud": "0.2",
    }
    assert Decimal(_assess(sid, key, detail=detail).actual) == Decimal(2603)
    with pytest.raises(ValueError, match="分母为零"):
        _assess(sid, key, detail={**detail, "p2o5": "8"})
