from decimal import Decimal, ROUND_UP, localcontext
import json
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, evaluate_metric, load_rules, product_groups
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15.process_chemistry import calculate, field_rules, fields, shared_fields, validate_group

ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS = ROOT / "data" / "definitions"
STANDARDS = ("21257-2024", "21343-2023", "29140-2024", "29449-2024", "29438-2012")


def load_standard(number):
    return StandardDefinition.model_validate_json((DEFINITIONS / f"gb-{number}.json").read_bytes())


@pytest.mark.parametrize("number", STANDARDS)
def test_original_limits_and_all_rows_reach_application(number):
    standard = load_standard(number)
    spec, _ = load_rules(standard)
    cases = json.loads((ROOT / "standards" / "mappings" / f"GB{number}" / "cases.json").read_text(encoding="utf-8"))
    rows = {row["key"]: row for row in spec["rows"]}
    assert {case["row"] for case in cases} == set(rows)

    for case in cases:
        expected = "NOT_QUALIFIED" if case["expected"] == "超过限额" else f'LEVEL_{case["expected"]}'
        actual, _, grade = evaluate_metric(rows[case["row"]], case["value"])
        assert Decimal(actual) == Decimal(case["value"])
        assert grade.value == expected, case

    for group, selection in product_groups(spec).items():
        entries = {
            row["key"]: {"value": next(value for value in row["limits"] if value is not None)}
            for row in selection
        }
        direct = assess(standard, group, entries, confirmed=True)
        assert len(direct.results) == len(selection)
        for result, row in zip(direct.results, selection, strict=True):
            assert result.criterion == row.get("criterion")
            assert result.grade != "暂不能判定"

        entries = {}
        for row in selection:
            required = dict(fields(standard.id, row["key"]))
            assert required, row
            detail = {key: "1" for key in required}
            for key in detail:
                if key in {"energy_out", "tail_gas"}:
                    detail[key] = "0"
                elif key in {"calcium", "concentration", "electricity"}:
                    detail[key] = "100"
            entries[row["key"]] = {"detail": detail}
        assessed = assess(standard, group, entries, confirmed=True)
        assert all(item.grade != "暂不能判定" for item in assessed.results), (number, group)


@pytest.mark.parametrize(
    ("standard", "row", "inputs", "expected"),
    [
        (
            "gb-21257-2024", "caustic-liquid-45",
            {"upstream_net": "38000", "downstream_net": "1080", "output": "80",
             "concentration": "45.0", "total_output": "100"}, "410",
        ),
        (
            "gb-21257-2024", "pvc-combined-paste",
            {"upstream_net": "84000", "downstream_net": "44000", "output": "80", "total_output": "200"}, "970",
        ),
        (
            "gb-21257-2024", "pvc-monomer-general",
            {"downstream_net": "15000", "output": "100"}, "150",
        ),
        (
            "gb-21257-2024", "methane-chloride-no-entry",
            {"energy_in": "26000", "energy_out": "1000", "methylene_chloride": "40", "chloroform": "60"}, "250",
        ),
        (
            "gb-21257-2024", "methane-chloride-methyl",
            {"energy_in": "26000", "energy_out": "1000", "conversion": "500",
             "methylene_chloride": "40", "chloroform": "60"}, "255",
        ),
        (
            "gb-21343-2023", "calcium-carbide-energy",
            {"energy_in": "90000", "energy_out": "5475", "output": "100", "gas_yield": "315"}, "805",
        ),
        (
            "gb-21343-2023", "pva-acetylene",
            {"energy_in": "440234.4", "energy_out": "20000", "100-27": "100.0", "088-50": "99", "100-60H": ""},
            "1900",
        ),
        (
            "gb-29140-2024", "soda-ash-sun-dried-light",
            {"energy_in": "21000", "energy_out": "2120", "output": "70", "to_heavy": "30"}, "188.8",
        ),
        (
            "gb-29140-2024", "ammonia-heavy",
            {"energy_in": "36000", "energy_out": "1000", "output": "100"}, "350",
        ),
        (
            "gb-29449-2024", "all-steel-radial",
            {"energy_in": "22000", "energy_out": "500", "output": "100"}, "215",
        ),
        (
            "gb-29449-2024", "carbon-black-excluding-feedstock",
            {"energy_in": "16850", "energy_out": "350", "N330": "23", "N200": "10", "natural-gas": "6"}, "300",
        ),
        (
            "gb-29449-2024", "carbon-black-including-feedstock",
            {"energy_in": "16850", "energy_out": "350", "N330": "23", "N200": "10", "natural-gas": "6",
             "tail_gas": "8650", "feedstock": "82900"}, "1650",
        ),
        (
            "gb-29438-2012", "polyoxymethylene-new",
            {"energy_in": "217500", "energy_out": "7500", "output": "100"}, "2100",
        ),
    ],
)
def test_independent_calculations_and_ambient_context(standard, row, inputs, expected):
    required = dict(fields(standard, row))
    assert inputs.keys() <= required.keys()
    with localcontext() as context:
        context.prec = 2
        context.rounding = ROUND_UP
        actual = calculate(standard, row, inputs)
    assert actual == Decimal(expected)


@pytest.mark.parametrize(
    ("calcium", "corrected"),
    [("88.49", "3000"), ("88.5", "3000"), ("89.5", "3030"), ("90.5", "3060"), ("92", "3060")],
)
def test_carbide_total_calcium_correction_bounds(calcium, corrected):
    values = {"output": "100", "gas_yield": "315", "electricity": "321300", "calcium": calcium}
    assert calculate("gb-21343-2023", "calcium-carbide-electricity", values) == Decimal(corrected)


def test_carbide_pair_rejects_conflicting_quantity_and_allows_independent_result():
    standard = load_standard("21343-2023")
    by_energy = "calcium-carbide-energy"
    by_electricity = "calcium-carbide-electricity"
    outputs = {"output": "100", "gas_yield": "315"}
    rows = {
        by_energy: {"detail": {**outputs, "energy_in": "90000", "energy_out": "5475"}},
        by_electricity: {"detail": {**outputs, "electricity": "336000", "calcium": "90.5"}},
    }
    assert shared_fields(standard.id, "calcium-carbide") == ("output", "gas_yield")
    result = assess(standard, "calcium-carbide", rows, confirmed=True)
    assert [item.actual for item in result.results] == ["805", "3200.0"]
    assert result.results[0].grade != result.results[1].grade
    rows[by_electricity] = {"value": ""}
    partial = assess(standard, "calcium-carbide", rows, confirmed=True)
    assert partial.results[1].grade == "暂不能判定"

    with pytest.raises(ValueError, match="实测发气量"):
        validate_group(standard.id, {
            **rows,
            by_electricity: {"detail": {"output": "100.0", "gas_yield": "315.01"}},
        })


def test_carbon_black_pair_rejects_different_variety_mass():
    key1 = "carbon-black-excluding-feedstock"
    key2 = "carbon-black-including-feedstock"
    with pytest.raises(ValueError, match="N330合格品产量"):
        validate_group("gb-29449-2024", {key1: {"detail": {"N330": "100"}}, key2: {"detail": {"N330": "99"}}})


def test_process_chemistry_feedback_uses_product_specific_ranges():
    assert field_rules("gb-21257-2024", "caustic-liquid-45", "concentration", "detail") == {
        "domain": "nonnegative", "required": True, "minimum": Decimal("45"), "maximum": Decimal("100"),
    }
    assert field_rules("gb-21343-2023", "calcium-carbide-electricity", "calcium", "detail")["maximum"] == Decimal(100)
    assert not field_rules("gb-29449-2024", "carbon-black-including-feedstock", "N330", "detail")["required"]
    assert field_rules("gb-29140-2024", "ammonia-light", "output", "detail")["domain"] == "nonnegative"
    with pytest.raises(ValueError, match="请填写报告期袋装入库聚甲醛产量"):
        calculate("gb-29438-2012", "polyoxymethylene-new", {"energy_in": "100", "energy_out": "0"})


@pytest.mark.parametrize(
    ("standard", "row", "fields_override", "message"),
    [
        ("gb-21257-2024", "caustic-liquid-45",
         {"upstream_net": "9", "downstream_net": "1", "output": "10", "concentration": "44.9999999",
          "total_output": "10"}, "质量分数"),
        ("gb-21257-2024", "pvc-carbide-general",
         {"upstream_net": "9", "downstream_net": "1", "output": "20", "total_output": "19"}, "合格总产量"),
        ("gb-21343-2023", "calcium-carbide-electricity",
         {"output": "100", "gas_yield": "0", "electricity": "321300", "calcium": "90"}, "折标产量"),
        ("gb-21343-2023", "pva-ethylene", {"energy_in": "100", "energy_out": "0"}, "合格产量"),
        ("gb-29449-2024", "carbon-black-including-feedstock",
         {"energy_in": "100", "energy_out": "0", "feedstock": "0", "tail_gas": "101", "N330": "1"}, "负值"),
        ("gb-29438-2012", "polyoxymethylene-new",
         {"energy_in": "100", "energy_out": "0", "output": -1.0}, "浮点数"),
    ],
)
def test_invalid_detail_is_rejected(standard, row, fields_override, message):
    with pytest.raises((TypeError, ValueError), match=message):
        calculate(standard, row, fields_override)


def test_source_merged_limits_and_standard_missing_or_equal_classes():
    specs = {number: {row["key"]: row for row in load_rules(load_standard(number))[0]["rows"]}
             for number in STANDARDS}
    rows = specs["21257-2024"]
    assert rows["methane-chloride-no-entry"]["limits"] == ["220", "250", "290"]
    assert rows["methane-chloride-methyl"]["limits"] == rows["methane-chloride-chloroform"]["limits"] == [
        "255", "275", "320",
    ]
    for key in ("pvc-ethylene-paste", "pvc-combined-paste", "pvc-jiang-zhong-paste"):
        assert rows[key]["limits"] == ["900", "950", "1100"]
    rows = specs["29140-2024"]
    for kind in ("light", "heavy"):
        assert [Decimal(v) * Decimal("1.18") for v in rows[f"soda-ash-{kind}"]["limits"]] == [
            Decimal(v) for v in rows[f"soda-ash-sun-dried-{kind}"]["limits"]
        ]
    allyl = specs["21343-2023"]["bdo-allyl"]
    assert evaluate_metric(allyl, "890")[2] == Grade.LEVEL_1
    assert evaluate_metric(allyl, "890.0000001")[2] == Grade.LEVEL_3
    bias_tyre = specs["29449-2024"]["bias"]
    assert bias_tyre["limits"] == [None, None, "515"]
    assert evaluate_metric(bias_tyre, "215")[2] == Grade.LEVEL_3


@pytest.mark.parametrize(
    ("row", "criterion", "value"),
    [("polyoxymethylene-existing", "限定值", "2800"),
     ("polyoxymethylene-new", "准入值", "2100"),
     ("polyoxymethylene-advanced", "先进值", "2000")],
)
def test_pom_results_report_the_selected_criterion(row, criterion, value):
    standard = load_standard("29438-2012")
    result = assess(standard, row, {row: {"value": value}}, confirmed=True).results[0]
    assert result.criterion == criterion
    assert result.limits_text() == f"{criterion} ≤{value}"
    assert result.grade == f"符合{criterion}"
    failed = assess(standard, row, {row: {"value": value + ".0000001"}}, confirmed=True).results[0]
    assert failed.grade == f"未达到{criterion}"
