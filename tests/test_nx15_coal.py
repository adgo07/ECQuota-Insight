from decimal import ROUND_UP, Decimal, localcontext
import json
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import IndustrySnapshot, assess, evaluate_metric
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15.coal import calculate, fields, shared_fields, validate_group

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MAPPING_ROOT = _REPO_ROOT / "standards" / "mappings"
_DEFINITION_ROOT = _REPO_ROOT / "data" / "definitions" / "candidates"
_STANDARD_NUMBERS = ("29445-2025", "29995-2024", "30180-2024", "29436-2023", "21341-2022")


@pytest.mark.parametrize("number", _STANDARD_NUMBERS)
def test_source_table_boundaries(number):
    mapping = _MAPPING_ROOT / f"GB{number}"
    definitions = json.loads((_DEFINITION_ROOT / f"gb-{number}.json").read_text(encoding="utf-8"))
    rows = {row["key"]: row for row in definitions["rows"]}
    cases = json.loads((mapping / "cases.json").read_text(encoding="utf-8"))
    assert {case["row"] for case in cases} == set(rows)
    for case in cases:
        expected = "NOT_QUALIFIED" if case["expected"] == "超过限额" else f'LEVEL_{case["expected"]}'
        actual, _, grade = evaluate_metric(rows[case["row"]], case["value"])
        assert Decimal(actual) == Decimal(case["value"])
        assert grade.value == expected, case


_UNDERGROUND = {
    "net": "2500", "output": "1000", "mechanization": "90", "transport": "10",
    "gas": "2", "inflow": "600", "capacity": "0.9",
}
_SURFACE = {
    "net": "3000", "output": "1000", "method": "1", "strip": "6",
    "elevation": "40", "transport": "2000", "capacity": "10",
}


@pytest.mark.parametrize(
    ("kind", "values", "expected"),
    [
        ("underground", _UNDERGROUND, "2.375"),
        ("underground", {**_UNDERGROUND, "inflow": "600.0001"}, "2.325"),
        ("underground", {**_UNDERGROUND, "mechanization": "89.999", "transport": "10.0001"}, "2.300"),
        ("underground", {**_UNDERGROUND, "capacity": "0.899"}, "2.075"),
        ("surface", _SURFACE, "3.00"),
        ("surface", {**_SURFACE, "strip": "6.0001", "elevation": "40.0001", "transport": "2000.001"}, "2.64"),
        ("surface", {**_SURFACE, "capacity": "9.9999", "method": "2"}, "2.70"),
    ],
)
def test_coal_mining_uses_condition_table_inclusivity(kind, values, expected):
    assert calculate("gb-29445-2025", kind, values) == Decimal(expected)


@pytest.mark.parametrize(
    ("coal", "expected"),
    [("100", "160"), ("100.000000001", "157"), ("92.8571428571428", "163")],
)
def test_semi_coke_subtracts_correction_for_derived_yield(coal, expected):
    values = {"net": "10595", "output": "65", "coal": coal}
    assert calculate("gb-29995-2024", "semi-coke", values) == Decimal(expected)


@pytest.mark.parametrize(
    ("row", "values", "expected"),
    [
        ("mto-with-feedstock",
         {"energy_in": "305000", "energy_out": "40000", "recovery": "5000", "ethylene": "50", "propylene": "50"},
         "2600"),
        ("mtp-without-feedstock",
         {"energy_in": "380000", "energy_out": "25000", "recovery": "10000", "ethylene": "1", "propylene": "99"},
         "3450"),
        ("synthetic-natural-gas",
         {"energy_in": "120", "energy_out": "5", "recovery": "5", "output": "100"},
         "1.1"),
        ("direct-liquefaction",
         {"energy_in": "150000", "energy_out": "30000", "recovery": "5000", "output": "100"},
         "1150"),
    ],
)
def test_coal_conversion_subtracts_both_output_and_recovery(row, values, expected):
    assert calculate("gb-30180-2024", row, values) == Decimal(expected)


@pytest.mark.parametrize(
    ("row", "values", "expected"),
    [
        ("ethylene-glycol-ethylene",
         {"energy_in": "910.03", "energy_out": "100", "meg": "1", "deg": "1", "teg": "1", "eo": "0"},
         "335"),
        ("dimethyl-ether",
         {"energy_in": "475100", "methanol": "1000000", "energy_out": "34500", "output": "1000"},
         "1120"),
        ("methanol-anthracite-continuous", {"energy_in": "140000", "energy_out": "2000", "output": "100"},
         "1380"),
    ],
)
def test_methanol_derivatives_use_product_specific_inputs(row, values, expected):
    with localcontext() as caller:
        caller.prec = 4
        caller.rounding = ROUND_UP
        observed = calculate("gb-29436-2023", row, values)
    assert observed == Decimal(expected)


@pytest.mark.parametrize(
    ("number", "row", "values", "expected"),
    [
        ("29995-2024", "semi-coke", {"net": "600", "output": "60", "coal": "130"}, "-5"),
        ("21341-2022", "high-carbon-ferrochromium-electricity",
         {"output": "100", "composition": "50", "actual": "100000", "ore": "25", "ratio": "2.2"},
         "-200"),
    ],
)
def test_source_correction_preserves_negative_comparison_value(number, row, values, expected):
    standard = f"gb-{number}"
    rules = json.loads((_DEFINITION_ROOT / f"{standard}.json").read_text(encoding="utf-8"))
    rule = next(item for item in rules["rows"] if item["key"] == row)
    compare = calculate(standard, row, values)
    assert compare == Decimal(expected)
    assert evaluate_metric(rule, compare)[2].value == "LEVEL_1"


@pytest.mark.parametrize(
    ("number", "row", "minimum", "invalid"),
    [
        ("29445-2025", "underground", "0", "-0.0000001"),
        ("29445-2025", "surface", "0", "-0.0000001"),
        ("29995-2024", "semi-coke", "-15", "-15.0000001"),
        ("21341-2022", "high-carbon-ferrochromium-electricity", "-3200", "-3200.0000001"),
    ],
)
def test_compare_domain_blocks_impossible_values(number, row, minimum, invalid):
    rules = json.loads((_DEFINITION_ROOT / f"gb-{number}.json").read_text(encoding="utf-8"))
    rule = next(item for item in rules["rows"] if item["key"] == row)
    assert evaluate_metric(rule, minimum)[2] == Grade.LEVEL_1
    with pytest.raises(ValueError):
        evaluate_metric(rule, invalid)


def test_activated_carbon_uses_standardized_output():
    values = {"net": "143000", "output": "110"}
    assert calculate("gb-29995-2024", "columnar-without-feedstock", values) == Decimal("1300")


_CHROMIUM = {"output": "95", "composition": "50", "actual": "286900", "ore": "41", "ratio": "2.2"}


def test_ferroalloy_adjusts_primary_by_ore_grade_and_keeps_combined_metric_independent():
    standard = "gb-21341-2022"
    product = "high-carbon-ferrochromium"
    assert calculate(standard, f"{product}-electricity", _CHROMIUM) == Decimal("3100")
    assert calculate(standard, f"{product}-electricity", {**_CHROMIUM, "ore": "39"}) == Decimal("2940")
    with pytest.raises(ValueError, match="当前无法判定"):
        calculate(standard, f"{product}-electricity", {**_CHROMIUM, "ratio": "2.19999"})
    energy = {"output": "95", "composition": "50", "smelt": "66000", "power": "4000",
              "carbon": "8000", "recovery": "2000"}
    assert calculate(standard, f"{product}-comprehensive", energy) == Decimal("800")
    assert len(fields(standard, f"{product}-comprehensive")) == 6


def test_ferroalloy_two_detail_metrics_must_use_same_product_inputs():
    entries = {
        "high-carbon-ferrochromium-electricity": {"detail": {"output": "95", "composition": "50"}},
        "high-carbon-ferrochromium-comprehensive": {"detail": {"output": "95.0", "composition": "50"}},
    }
    validate_group("gb-21341-2022", entries)
    entries["high-carbon-ferrochromium-comprehensive"]["detail"]["output"] = "96"
    with pytest.raises(ValueError, match="实物产量"):
        validate_group("gb-21341-2022", entries)


def test_ferroalloy_retains_valid_metric_when_other_detail_is_missing(tmp_path, monkeypatch):
    number = "gb-21341-2022"
    product = "high-carbon-ferrochromium"
    electricity = f"{product}-electricity"
    comprehensive = f"{product}-comprehensive"
    standard = StandardDefinition.model_validate_json((_DEFINITION_ROOT.parent / f"{number}.json").read_bytes())
    entries = {
        electricity: {"detail": {**_CHROMIUM, "output": ""}},
        comprehensive: {"detail": {
            "output": "95", "composition": "50", "smelt": "66000", "power": "4000",
            "carbon": "8000", "recovery": "2000",
        }},
    }
    assert shared_fields(number, product) == ("output", "composition")
    assert shared_fields("gb-29445-2025", "underground") == ()
    record = assess(standard, product, entries, confirmed=True)
    assert [item.grade for item in record.results] == ["暂不能判定", "1级"]

    path = tmp_path / "铁合金试算.json"
    path.write_text(record.model_dump_json(), encoding="utf-8")

    def unavailable_rules(_standard):
        raise RuntimeError("当前规则不可用")

    monkeypatch.setattr("uebench.application.industry_benchmark.load_rules", unavailable_rules)
    restored = IndustrySnapshot.model_validate_json(path.read_bytes())
    assert restored == record


def test_charge_ferrochromium_rejects_product_outside_chromium_content_range():
    number = "gb-21341-2022"
    row = "charge-ferrochromium-electricity"
    valid = {**_CHROMIUM, "output": "100", "composition": "45", "actual": "270000", "ore": "40", "ratio": "1.5"}
    assert calculate(number, row, valid) == Decimal("3000")
    with pytest.raises(ValueError, match="45%至52%"):
        calculate(number, row, {**valid, "composition": "44.999"})


def test_blast_furnace_uses_reference_tonnage_and_coke_instead_of_electricity():
    values = {"output": "130", "composition": "50", "actual": "125000", "ore": "38"}
    row = "blast-furnace-ferromanganese-coke"
    assert calculate("gb-21341-2022", row, values) == Decimal("1280")
    assert fields("gb-21341-2022", "blast-furnace-ferromanganese-electricity") == []


@pytest.mark.parametrize(
    ("overrides", "error", "expected_message"),
    [
        ({"gas": "2.1"}, ValueError, "瓦斯等级"),
        ({"output": "0"}, ValueError, "产量"),
        ({"net": "-1"}, ValueError, "非负值"),
        ({"capacity": None}, ValueError, "不是数值"),
        ({"capacity": 0.9}, TypeError, "浮点数"),
    ],
)
def test_bad_mining_inputs_block_before_comparison(overrides, error, expected_message):
    with pytest.raises(error, match=expected_message):
        calculate("gb-29445-2025", "underground", {**_UNDERGROUND, **overrides})
