import json
from decimal import Decimal, ROUND_UP, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, evaluate_metric, load_rules, product_groups
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15.construction_products import (
    calculate, context_fields, evaluated_limits, fields, shared_fields, validate_group,
)


ROOT = Path(__file__).resolve().parents[1]
CERAMIC = "gb-21252-2023"
GLASS = "gb-21340-2019"
WOOL = "gb-30183-2013"
MEMBRANE = "gb-30184-2013"
MULLITE = "gb-36891-2018"


def load_standard(standard_id):
    return StandardDefinition.model_validate_json(
        (ROOT / "data" / "definitions" / f"{standard_id}.json").read_bytes()
    )


@pytest.mark.parametrize("standard_id", (CERAMIC, GLASS, WOOL, MEMBRANE, MULLITE))
def test_independent_threshold_cases_reach_the_candidate_evaluator(standard_id):
    standard = load_standard(standard_id)
    spec, _ = load_rules(standard)
    mapping = ROOT / "standards" / "mappings" / standard_id.upper().replace("GB-", "GB")
    cases = json.loads((mapping / "cases.json").read_text(encoding="utf-8"))
    rows = {row["key"]: row for row in spec["rows"]}
    assert {case["row"] for case in cases} == set(rows)
    for case in cases:
        row = rows[case["row"]]
        expected = case["expected"]
        if row.get("criterion"):
            assert len([limit for limit in row["limits"] if limit is not None]) == 1
            expected = Grade.LEVEL_1 if expected == "达到" else Grade.NOT_QUALIFIED
        elif expected == "超过限额":
            expected = Grade.NOT_QUALIFIED
        else:
            expected = Grade[f"LEVEL_{expected}"]
        actual, _, grade = evaluate_metric(
            row, case["value"], standard_id=standard_id, conditions=case.get("conditions")
        )
        assert Decimal(actual) == Decimal(case["value"])
        assert grade == expected, case


def test_ceramic_thermal_inputs_and_separate_thickness_thresholds():
    values = {"fuel_heat": "2930760", "purchased_heat": "25000", "electricity": "1000", "output": "10"}
    row = "ceramic-tile-le-0-2"
    parts = {"lt15": "25", "15to18": "25", "18to20": "25", "20to25": "0", "25to30": "0", "ge30": "25"}
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.rounding = ROUND_UP
        # 100 kgce fuel + 0.853 kgce heat + 122.9 kgce electricity.
        assert calculate(CERAMIC, row, values) == Decimal("22.3753")
        assert evaluated_limits(CERAMIC, row, ["4.5", "5.5", "7.0"], parts) == [
            Decimal("6.08625"), Decimal("7.43875"), Decimal("9.46750"),
        ]
    assert context_fields(CERAMIC, "dry-pressed-roof-tile-le-0-2") == []
    assert evaluated_limits(CERAMIC, "alumina-grinding-ball-90-series", ["295", "320", "370"], {
        "alumina": "99",
    }) == [Decimal("348.10"), Decimal("377.60"), Decimal("436.60")]
    with pytest.raises(ValueError, match="整百分点"):
        evaluated_limits(CERAMIC, "alumina-grinding-ball-90-series", ["295"], {"alumina": "90.9"})
    with pytest.raises(ValueError, match="等于100%"):
        evaluated_limits(CERAMIC, row, ["4.5"], {**parts, "lt15": "24.99"})
    with pytest.raises(ValueError, match="产量.*大于0"):
        calculate(CERAMIC, row, {**values, "output": "0"})


def test_glass_normalizes_only_main_fuel_and_uses_the_correct_output_units():
    glass_inputs = {"main_fuel": "1134", "other_energy": "100", "kiln_factor": "1.05", "fuel_factor": "1.08", "output": "100"}
    # The kiln/fuel product 1.134 applies to 1134 alone: (1000 + 100) / 100.
    assert calculate(GLASS, "flat-eq-500", glass_inputs) == 11
    assert calculate(GLASS, "rolled-solar-le-300", glass_inputs) == 11
    assert "重量箱" in fields(GLASS, "flat-eq-500")[-1][1]
    assert "（t）" in fields(GLASS, "rolled-solar-le-300")[-1][1]
    with pytest.raises(ValueError, match="混合燃料"):
        calculate(GLASS, "flat-eq-500", {**glass_inputs, "fuel_factor": "1.07"})
    assert calculate(GLASS, "tempered-curved-low-e-19", {"electricity": "1682", "output": "100"}) == Decimal("16.82")
    assert calculate(GLASS, "cast-stone", {"fuel": "40000", "electricity_ce": "14000", "output": "100"}) == 540


def test_wool_requires_shared_production_and_separate_denominators():
    energy = "comparable-energy--existing"
    coke = "comparable-coke--existing"
    output = dict.fromkeys(shared_fields(WOOL, "existing"), "0")
    output.update(bulk_le1_4="120", board_gt1_4to1_6="60", strip_gt1_6to1_8="90")
    # Comprehensive denominator 95 + 60 + 110 = 265, coke denominator 100 + 60 + 100 = 260.
    e = {**output, "total": "129850.0"}
    c = {**output, "total": "67600"}
    assert calculate(WOOL, energy, e) == 490
    assert calculate(WOOL, coke, c) == 260
    with pytest.raises(ValueError, match="修约至一位"):
        calculate(WOOL, energy, {**e, "total": "129850.01"})
    inputs = {energy: {"detail": e}, coke: {"detail": c}}
    validate_group(WOOL, inputs)
    standard = load_standard(WOOL)
    spec, _ = load_rules(standard)
    assert set(row["key"] for row in product_groups(spec)["existing"]) == {energy, coke}
    result = assess(standard, "existing", inputs, confirmed=True)
    assert [item.grade for item in result.results] == ["符合限定值", "符合限定值"]
    with pytest.raises(ValueError, match="同报告期"):
        validate_group(WOOL, {energy: {"detail": e}, coke: {"detail": {**c, "bulk_le1_4": "119.99"}}})


@pytest.mark.parametrize(("row", "areas", "heat", "expected"), [
    ("sbs-app--admission", {"area3": "1000", "area4": "1000", "area5": "0"}, "13657528", "200"),
    ("self-adhesive-carrier--existing", {"area2": "1000", "area3": "0", "area4": "1000"}, "12895520", "220"),
    ("self-adhesive-no-carrier--advanced", {"area1_2": "1000", "area1_5": "0", "area2": "1000"}, "5618343.6", "90"),
])
def test_membrane_uses_the_table_area_factor_and_thousand_square_meters(row, areas, heat, expected):
    # The equivalent areas are 2.33, 2.00 and 2.13 thousand square meters, respectively.
    assert calculate(MEMBRANE, row, {**areas, "fuel_heat": heat, "electricity": "0"}) == Decimal(expected)


def test_mullite_fallback_gas_coefficient_and_electricity_stay_distinct():
    assert calculate(MULLITE, "sintered-mullite", {
        "natural_gas": "1000", "gas_factor": "1.2143", "other_energy": "135.7", "output": "10",
    }) == 135
    assert calculate(MULLITE, "sintered-mullite", {
        "natural_gas": "1000", "gas_factor": "1.2", "other_energy": "150.1", "output": "10",
    }) == Decimal("135.01")
    assert calculate(MULLITE, "fused-mullite", {"electricity": "13200", "output": "10"}) == 1320
    with pytest.raises(TypeError, match="浮点数"):
        calculate(MULLITE, "fused-mullite", {"electricity": 13200.0, "output": "10"})
