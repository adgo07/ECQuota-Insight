"""十项化工和化纤标准的原文边界与独立试算样例。"""
from decimal import Decimal, localcontext
import json
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import adapter_for, assess, evaluate_metric, load_rules, product_groups
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15 import remaining_chemical

ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS = ROOT / "data" / "definitions"
ROW_COUNTS = {
    "21344-2023": 18, "29141-2024": 25, "29141-2012": 36, "30251-2024": 14,
    "30530-2024": 1, "31830-2024": 2, "32051-2024": 6, "40878-2021": 3,
    "46029-2025": 2, "36889-2025": 48,
}
EXPECTED = {
    "1": Grade.LEVEL_1, "2": Grade.LEVEL_2, "3": Grade.LEVEL_3, "超过限额": Grade.NOT_QUALIFIED,
}


def _standard(number):
    return StandardDefinition.model_validate_json((DEFINITIONS / f"gb-{number}.json").read_bytes())


@pytest.mark.parametrize("number,expected_rows", ROW_COUNTS.items())
def test_source_boundaries_use_every_candidate_row(number, expected_rows):
    standard = _standard(number)
    spec, digest = load_rules(standard)
    assert len(digest) == 64
    assert adapter_for(standard.id) is remaining_chemical
    rows = {row["key"]: row for row in spec["rows"]}
    assert len(rows) == len(spec["rows"]) == expected_rows
    cases_file = ROOT / "standards" / "mappings" / f"GB{number}" / "cases.json"
    cases = json.loads(cases_file.read_text(encoding="utf-8"))
    assert {case["row"] for case in cases} == rows.keys()
    with localcontext() as ambient:
        ambient.prec = 2
        for case in cases:
            row = rows[case["row"]]
            _, _, grade = evaluate_metric(row, case["value"], standard_id=standard.id, conditions=case.get("conditions"))
            assert grade == EXPECTED[case["expected"]], case
    for row in rows.values():
        fields = remaining_chemical.fields(standard.id, row["key"])
        assert fields and len(dict(fields)) == len(fields)


@pytest.mark.parametrize("number,row,inputs,expected", [
    ("21344-2023", "ammonia-premium-anthracite",
     {"energy": "109800", "export": "1800", "output": "100", "methanol_equivalent": "100",
      "joint_coal": "2060", "joint_power": "1800"}, "1100"),
    # 折纯氮为80.6001 t，按式（1）得100 t氨；9.8 t折纯氨水另贡献10 t。
    ("21344-2023", "ammonia-pulverized-coal",
     {"energy": "160800", "nitrogen": "80.6001", "aqueous": "9.8", "own": "12",
      "commercial": "4", "stock_change": "-6"}, "1340"),
    ("21344-2023", "ammonium-bicarbonate",
     {"electricity": "160", "allocated": "20", "output": "8", "agreed": "2"}, "18"),
    ("21344-2023", "urea-electric",
     {"energy": "1230", "export": "80", "output": "7", "agreed": "3"}, "115"),
    ("21344-2023", "map-powder-slurry",
     {"energy": "1400", "output": "10"}, "140"),
    ("21344-2023", "potassium-mannheim",
     {"energy": "1700", "output": "10"}, "170"),
    ("29141-2024", "acid-sulfur-fuming-recovery",
     {"energy": "100", "export": "1800", "output": "20", "pure": "100"}, "-85"),
    ("29141-2024", "acid-sulfur-fuming",
     {"energy": "100", "export": "1690", "output": "20", "pure": "106"}, "-75"),
    ("29141-2024", "nitric-acid",
     {"energy": "0", "export": "250", "output": "100", "pure": "50"}, "-5"),
    ("29141-2024", "acetic-acid",
     {"energy": "900", "export": "100", "acetic_equivalent": "10"}, "80"),
    ("29141-2024", "isp-enrichment", {"energy": "9600", "output": "10"}, "960"),
    ("29141-2012", "sulfur-1-energy", {"energy": "150", "export": "1300", "output": "20", "pure": "50"}, "-115"),
    ("29141-2012", "sulfur-1-electricity", {"electricity": "850", "output": "20", "pure": "50"}, "85"),
    ("30251-2024", "refinery",
     {"energy": "9666.7", "heat": "-100", "feed": "1000", "weighted_units": "1000",
      "temperature": "0", "capacity": "1500000", "steam": "0", "electricity": "0"}, "6.25"),
    ("30251-2024", "polypropylene-gas",
     {"energy": "2430", "homo": "10", "random_very_low": "10"}, "100"),
    ("30251-2024", "polypropylene-liquid",
     {"energy": "1411", "random_very_low": "10"}, "100"),
    ("30251-2024", "po-ethylbenzene",
     {"energy": "9500", "export": "500", "output": "10", "co_output": "10"}, "450"),
    ("30251-2024", "phthalic-anhydride",
     {"energy": "10", "export": "2970", "output": "10"}, "-296"),
    ("30530-2024", "dimethylsiloxane",
     {"energy": "6492.8", "silicon": "1", "chloromethane": "1", "hydrolysate": "2",
      "cyclic": "2", "linear": "0.4", "external": "10"}, "660"),
    ("30530-2024", "dimethylsiloxane",
     {"energy": "1000", "silicon": "5", "silicon_rate": "40", "chloromethane": "1", "chloromethane_rate": "100",
      "cyclic": "1", "external": "2", "conversion": "0.5"}, "650"),
    ("31830-2024", "tdi", {"energy": "4000", "auxiliary": "1000", "export": "1600", "output": "10"}, "340"),
    ("31830-2024", "mdi", {"energy": "1800", "output": "10"}, "180"),
    ("32051-2024", "tio2-rutile",
     {"energy": "10000", "export": "400", "waste_acid": "1000", "output": "10"}, "860"),
    ("32051-2024", "iron-oxide-red", {"energy": "6500", "output": "10"}, "650"),
    ("40878-2021", "glucose-oxidation", {"energy": "1560", "output": "10"}, "156"),
    ("46029-2025", "formaldehyde-silver",
     {"energy": "20.6", "methanol": "1", "export": "20", "output": "2", "pure": "50"}, "680"),
    ("46029-2025", "formaldehyde-iron-molybdenum",
     {"energy": "20", "methanol": "1", "methanol_rate": "600", "export": "5", "output": "2", "pure": "50"}, "615"),
    ("36889-2025", "pet-direct-poy",
     {"energy": "880", "output": "10", "density": "136.5", "special": "5"}, "40"),
    ("36889-2025", "recycled-staple",
     {"energy": "2000", "output": "10", "density": "22.2", "spec": "hollow-2d"}, "200"),
    ("36889-2025", "recycled-staple",
     {"energy": "2000", "output": "10", "density": "22.21", "spec": "hollow-2d"}, "160"),
    ("36889-2025", "pva-soluble",
     {"energy": "41500", "output": "10", "spec": "SS-2"}, "1000"),
    ("36889-2025", "pa6-fdy",
     {"energy": "2490", "output": "10", "density": "77.81"}, "249"),
])
def test_independently_calculated_examples(number, row, inputs, expected):
    with localcontext() as ambient:
        ambient.prec = 3
        assert remaining_chemical.calculate(f"gb-{number}", row, inputs) == Decimal(expected)


def _entries(rows, **data):
    return {row["key"]: {
        "detail": {key: data.get(key, "") for key, _ in remaining_chemical.fields("gb-29141-2012", row["key"])}
    } for row in rows}


def test_legacy_acid_reports_parallel_requirements_and_uses_shared_denominator():
    standard = _standard("29141-2012")
    rows = product_groups(load_rules(standard)[0])["sulfur-1"]
    entries = _entries(rows, energy="150", export="1300", electricity="851", output="20", pure="50")
    snapshot = assess(standard, "sulfur-1", entries, confirmed=True)
    assert [(result.actual, result.grade) for result in snapshot.results] == [
        ("-115", "符合限定值"), ("85.1", "未达到限定值"),
    ]
    entries["sulfur-1-electricity"]["detail"]["pure"] = "49"
    with pytest.raises(ValueError, match="相同报告期"):
        assess(standard, "sulfur-1", entries, confirmed=True)
    entries["sulfur-1-electricity"]["detail"]["pure"] = ""
    snapshot = assess(standard, "sulfur-1", entries, confirmed=True)
    assert [result.grade for result in snapshot.results] == ["符合限定值", "暂不能判定"]


def test_potassium_two_applicable_limit_adjustments_accumulate():
    standard = _standard("21344-2023")
    row = product_groups(load_rules(standard)[0])["potassium-mannheim"][0]
    for value, expected in [("160", Grade.LEVEL_1), ("160.0000001", Grade.LEVEL_2), ("175", Grade.LEVEL_3)]:
        _, limits, grade = evaluate_metric(
            row, value, standard_id=standard.id, conditions={"granulated": "1", "cold_winter": "1"}
        )
        assert limits == ["160", "165", "175"] and grade == expected
    with pytest.raises(ValueError, match="只能填"):
        evaluate_metric(row, "160", standard_id=standard.id, conditions={"granulated": "2", "cold_winter": "1"})


def test_chlorohydrin_has_one_applicable_grade_and_factor_is_exact():
    standard = _standard("30251-2024")
    row = product_groups(load_rules(standard)[0])["po-chlorohydrin"][0]
    assert evaluate_metric(row, "380", standard_id=standard.id)[1:] == ([None, None, "380"], Grade.LEVEL_3)
    assert evaluate_metric(row, "380.0000001", standard_id=standard.id)[2] == Grade.NOT_QUALIFIED


@pytest.mark.parametrize("number,row,inputs,error", [
    ("40878-2021", "starch-enzyme", {"energy": "100", "output": "0"}, "必须大于0"),
    ("36889-2025", "spandex", {"energy": "100", "output": "1", "density": "0"}, "必须大于0"),
    ("36889-2025", "pva-strong", {"energy": "100", "output": "1", "spec": "S-9"}, "维纶规格"),
    ("36889-2025", "spandex", {"energy": "100", "output": "1", "density": "10", "special": "2"}, "不能超过"),
    ("32051-2024", "tio2-rutile", {"energy": "100", "output": "1", "waste_acid": "101"}, "不能超过"),
    ("46029-2025", "formaldehyde-silver", {"energy": "100", "output": "1", "methanol": "1", "pure": "101"}, "计量范围"),
    ("21344-2023", "ammonia-natural-gas", {"energy": "100", "output": "1", "nitrogen": "9"}, "择一填写"),
])
def test_invalid_detail_conditions(number, row, inputs, error):
    with pytest.raises(ValueError, match=error):
        remaining_chemical.calculate(f"gb-{number}", row, inputs)


def test_chemistry_authoritative_decimal_inputs_reject_float():
    with pytest.raises(TypeError, match="浮点数"):
        remaining_chemical.calculate("gb-40878-2021", "starch-fermentation", {"energy": 272.0, "output": "1"})


def test_ammonia_detail_selects_one_of_two_output_methods():
    standard = "gb-21344-2023"
    row = "ammonia-natural-gas"
    (_, instrument), (_, product) = remaining_chemical.detail_variants(standard, row)
    assert instrument == ("output",)
    assert product == ("nitrogen", "aqueous", "own", "commercial", "stock_change")
    assert remaining_chemical.calculate(standard, row, {"energy": "100", "output": "1", "own": ""}) == 100
    assert remaining_chemical.calculate(standard, row, {"energy": "100", "output": "", "own": "1"}) == 100
    with pytest.raises(ValueError, match="请填写液氨表计产量"):
        remaining_chemical.calculate(standard, row, {"energy": "100", "output": "", "own": ""})


def test_refinery_pipe_length_is_conditional_and_errors_name_the_field():
    standard = "gb-30251-2024"
    row = "refinery"
    assert remaining_chemical.field_dependencies(standard, row, "pipe_length", "detail") == [("pipeline", "gt", "0")]
    detail = {"energy": "9000", "heat": "-100", "feed": "1000", "weighted_units": "1000",
              "temperature": "-10", "capacity": "1500000", "steam": "0", "electricity": "0"}
    assert remaining_chemical.calculate(standard, row, detail) > 0
    with pytest.raises(ValueError, match="请填写涉及用能的管道长度"):
        remaining_chemical.calculate(standard, row, {**detail, "pipeline": "1"})
    with pytest.raises(ValueError, match="原油及外购原料油加工量.*必须大于0"):
        remaining_chemical.calculate(standard, row, {**detail, "feed": "0"})


def test_legacy_acid_invalid_shared_value_does_not_hide_valid_parallel_metric():
    standard = _standard("29141-2012")
    rows = product_groups(load_rules(standard)[0])["sulfur-1"]
    entries = _entries(rows, energy="150", export="1300", electricity="851", output="20", pure="50")
    entries["sulfur-1-electricity"]["detail"]["pure"] = "0"
    snapshot = assess(standard, "sulfur-1", entries, confirmed=True)
    assert snapshot.results[0].actual == "-115"
    assert "硫酸的当量比例" in snapshot.results[1].inputs["待补或待核"]
