import json
from decimal import Decimal, ROUND_UP, localcontext
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, evaluate_metric, load_rules
from uebench.domain import gb30185
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15 import remaining_products as adapter


ROOT = Path(__file__).resolve().parents[1]
STANDARDS = (
    adapter.GLASS, adapter.FRICTION, adapter.ALUMINUM, adapter.PAPER, adapter.SUGAR,
    adapter.BEER, adapter.LEATHER, adapter.CERAMICS, adapter.FIBER, adapter.PANELS,
)
BASE_CERAMICS = {"decoration": "无", "body": "无", "glaze": "无"}


def _standard(standard_id):
    location = ROOT / "data" / "definitions" / f"{standard_id}.json"
    return StandardDefinition.model_validate_json(location.read_bytes())


def _base_conditions(standard_id, row):
    if standard_id == adapter.PAPER and row.startswith("paper-"):
        result = {"pulp_scope": "分别核算"}
        if row.startswith(("paper-tissue-", "paper-wiping-")):
            result["drying"] = "常规干燥"
        if row in {"paper-thermal-carbon", "paper-sublimation-transfer"}:
            result["coating"] = "无"
        return result
    if standard_id == adapter.CERAMICS:
        return BASE_CERAMICS
    if standard_id == adapter.FIBER and row.startswith("fiber-"):
        return {"blowing": "甩丝"}
    return {}


@pytest.mark.parametrize("standard_id", STANDARDS)
def test_source_verified_limit_boundaries(standard_id):
    spec, _ = load_rules(_standard(standard_id))
    directory = ROOT / "standards" / "mappings" / standard_id.upper().replace("GB-", "GB")
    cases = json.loads((directory / "cases.json").read_bytes())
    rows = {row["key"]: row for row in spec["rows"]}
    assert set(rows) == {case["row"] for case in cases}
    for case in cases:
        key = case["row"]
        actual, _, result = evaluate_metric(
            rows[key], case["value"], standard_id=standard_id, conditions=_base_conditions(standard_id, key),
        )
        expected = case["expected"]
        grade = Grade.NOT_QUALIFIED if expected == "超过限额" else Grade[f"LEVEL_{expected}"]
        assert Decimal(actual) == Decimal(case["value"])
        assert result == grade, case


@pytest.mark.parametrize(("row", "fine_le5", "fine_gt5", "coarse", "expected"), [
    ("tank-fine--existing", "2", "7", "0", "100"),
    ("tank-coarse--admission", "0", "0", "10", "100"),
    ("tank-fine--advanced", "0", "6", "2.8", "125"),
    ("tank-coarse--existing", "0", "2.5", "6.5", "100"),
    ("tank-medium-alkali--existing", "2", "7", "0", "100"),
])
def test_glass_folds_tank_output_by_actual_structure(row, fine_le5, fine_gt5, coarse, expected):
    detail = {"energy": "1.1", "export": "0.1", "fine_le5": fine_le5, "fine_gt5": fine_gt5, "coarse": coarse}
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.rounding = ROUND_UP
        assert adapter.calculate(adapter.GLASS, row, detail) == Decimal(expected)


def test_glass_crucible_separates_ball_and_tex_weighted_yarn():
    standard_id = adapter.GLASS
    assert adapter.calculate(standard_id, "crucible-alkali-free-ball--existing", {
        "energy": "3", "export": "1", "output": "4",
    }) == 500
    yarn = "crucible-yarn--existing"
    detail = {key: "1" for key, _ in adapter.fields(standard_id, yarn)}
    detail.update(energy="2.16", export="0.09")
    # One tonne in each of the eight tex bands gives 20.7 comparable tonnes.
    assert adapter.calculate(standard_id, yarn, detail) == 100
    with pytest.raises(ValueError, match="产量相同"):
        adapter.calculate(standard_id, "tank-fine--existing", {
            "energy": "1", "export": "0", "fine_le5": "5", "fine_gt5": "5", "coarse": "10",
        })
    with pytest.raises(ValueError, match="主体产量"):
        adapter.calculate(standard_id, "tank-coarse--admission", {
            "energy": "1", "export": "0", "fine_le5": "0", "fine_gt5": "7", "coarse": "5",
        })


def test_friction_two_metrics_share_electricity_and_output():
    standard = _standard(adapter.FRICTION)
    energy = "friction-energy--existing"
    power = "friction-electricity--existing"
    detail = {"electricity": "1000", "output": "2"}
    entries = {
        energy: {"detail": {**detail, "coal_heat": "29308", "oil_heat": "41868", "gas_heat": "35588"}},
        power: {"detail": detail},
    }
    assert adapter.shared_fields(standard.id, "friction--existing") == ("electricity", "output")
    result = assess(standard, "friction--existing", entries, confirmed=True)
    assert [Decimal(metric.actual) for metric in result.results] == [Decimal("63.27145"), Decimal(500)]
    assert [metric.grade for metric in result.results] == ["符合限定值", "符合限定值"]
    with pytest.raises(ValueError, match="相同"):
        assess(standard, "friction--existing", {**entries, power: {"detail": {**detail, "output": "5"}}}, confirmed=True)


def test_net_inputs_area_and_distinct_wood_panel_scope():
    assert adapter.calculate(adapter.ALUMINUM, "decorative-coated", {"energy": "7000", "output": "20000"}) == 3500
    assert adapter.calculate(adapter.SUGAR, "cane--admission", {"energy": "3500", "export": "300", "output": "10"}) == 320
    assert adapter.calculate(adapter.PANELS, "plywood-full", {
        "front_energy": "1100", "back_energy": "600", "output": "10",
    }) == 170
    assert adapter.calculate(adapter.PANELS, "plywood-front", {"energy": "1100", "output": "10"}) == 110
    assert adapter.calculate(adapter.PANELS, "plywood-back", {"energy": "600", "output": "10"}) == 60
    with pytest.raises(ValueError, match="扣除用能"):
        adapter.calculate(adapter.SUGAR, "beet--existing", {"energy": "10", "export": "11", "output": "1"})
    with pytest.raises(ValueError, match="大于0"):
        adapter.calculate(adapter.PANELS, "mdf", {"energy": "10", "output": "0"})
    with pytest.raises(TypeError, match="浮点"):
        adapter.calculate(adapter.ALUMINUM, "decorative-coated", {"energy": 7000.0, "output": "20000"})


def test_aluminum_detail_preserves_the_full_value_in_both_entry_points():
    row = "decorative-coated"
    detail = {"energy": "7000.000000000000000001", "output": "20000"}
    assert adapter.fields(adapter.ALUMINUM, row) == gb30185.fields(gb30185.STANDARD_ID, row)
    with localcontext() as ambient:
        ambient.prec, ambient.rounding = 2, ROUND_UP
        expected = Decimal("3500.0000000000000000005")
        assert gb30185.calculate(gb30185.STANDARD_ID, row, detail) == expected
        assert adapter.calculate(adapter.ALUMINUM, row, detail) == expected


def test_paper_air_dry_tonnage_and_credits_are_separate():
    detail = {
        "energy": "1000", "electricity": "100", "heat": "100", "main_recovery": "10",
        "waste_recovery": "5", "alkali_recovery": "0.702", "output": "10", "moisture": "55",
    }
    # 5 Adt. Total 1000 + 12.29 + 3.412 - 10 - 5 - 0.702 = 1000 kgce.
    assert adapter.calculate(adapter.PAPER, "pulp-bleached-chemical-wood-self", detail) == 200
    with pytest.raises(ValueError, match="低于100%"):
        adapter.calculate(adapter.PAPER, "pulp-bleached-chemical-wood-self", {**detail, "moisture": "100"})


def test_paper_adjustments_follow_table_footnotes_and_combined_scope():
    standard = _standard(adapter.PAPER)
    rows = {row["key"]: row for row in load_rules(standard)[0]["rows"]}
    tissue = "paper-tissue-wood"
    assert adapter.evaluated_limits(adapter.PAPER, tissue, rows[tissue]["limits"], {
        "pulp_scope": "合并脱墨废纸浆", "drying": "热风穿透干燥（TAD）",
    }) == [800, 890, 980]
    assert adapter.evaluated_limits(adapter.PAPER, tissue, rows[tissue]["limits"], {
        "pulp_scope": "分别核算", "drying": "类热风穿透干燥（如QRT、eTAD）",
    }) == [480, 550, 620]
    thermal = "paper-thermal-carbon"
    assert adapter.evaluated_limits(adapter.PAPER, thermal, rows[thermal]["limits"], {
        "pulp_scope": "分别核算", "coating": "有",
    }) == [600, 650, 700]
    corrugated = "paper-corrugating-tube-board"
    conditions = {"pulp_scope": "合并未脱墨废纸浆"}
    assert adapter.evaluated_limits(adapter.PAPER, corrugated, rows[corrugated]["limits"], conditions) == [240, 285, 330]
    assert evaluate_metric(rows[corrugated], "240", standard_id=standard.id, conditions=conditions)[2] == Grade.LEVEL_1
    assert evaluate_metric(rows[corrugated], "240.0000001", standard_id=standard.id, conditions=conditions)[2] == Grade.LEVEL_2
    with pytest.raises(ValueError, match="核算范围"):
        adapter.evaluated_limits(adapter.PAPER, "paper-newsprint", [210, 240, 270], conditions)
    with pytest.raises(ValueError, match="纸机干燥"):
        adapter.evaluated_limits(adapter.PAPER, tissue, rows[tissue]["limits"], {"pulp_scope": "分别核算"})


def test_beer_and_recovered_dmf_apply_distinct_product_equivalents():
    beer = {"energy": "840", "export": "60", "wort": "11；22", "plato": "8;11"}
    # The cold wort becomes (88 + 242) / 11 = 30 kL of 11 degree Plato.
    assert adapter.calculate(adapter.BEER, "beer", beer) == 26
    dmf = {"energy": "14000", "dmf_output": "10;20", "dmf_concentration": "10；20"}
    # The two batches yield 20 + 20 = 40 standard tonnes of recovered DMF.
    assert adapter.calculate(adapter.LEATHER, "dmf", dmf) == 350
    with pytest.raises(ValueError, match="项目数"):
        adapter.calculate(adapter.BEER, "beer", {**beer, "wort": "11"})
    with pytest.raises(ValueError, match="原废液DMF质量分数第1项"):
        adapter.calculate(adapter.LEATHER, "dmf", {**dmf, "dmf_concentration": "0;20"})
    with pytest.raises(ValueError, match="实际冷麦汁量.*第2项"):
        adapter.calculate(adapter.BEER, "beer", {**beer, "wort": "11；错误"})
    with pytest.raises(ValueError, match="合格回收DMF产量至少一项须大于0"):
        adapter.calculate(adapter.LEATHER, "dmf", {**dmf, "dmf_output": "0;0"})


def test_integrated_leather_only_compares_third_grade():
    standard = _standard(adapter.LEATHER)
    spec, _ = load_rules(standard)
    row = next(row for row in spec["rows"] if row["key"] == "leather-3-joint")
    assert row["limits"] == [None, None, "156"]
    result = assess(standard, row["key"], {
        row["key"]: {"detail": {"energy": "1560", "output": "10"}},
    }, confirmed=True)
    assert Decimal(result.results[0].actual) == 156
    assert result.results[0].limits == [None, None, "156"]
    assert result.results[0].grade == "3级"


def test_ceramic_and_fiber_adjustments_and_actual_value_remain_distinct():
    key = "bone-quartz-multiple"
    conditions = {"decoration": "有", "body": "有", "glaze": "有"}
    assert adapter.evaluated_limits(adapter.CERAMICS, key, [1040, 1270, 1500], conditions) == [1095, 1340, 1580]
    assert adapter.calculate(adapter.CERAMICS, key, {"energy": "1070.42", "electricity": "200", "output": "1"}) == 1095
    with pytest.raises(ValueError, match="部分外购"):
        adapter.evaluated_limits(adapter.CERAMICS, key, [1040, 1270, 1500], {**conditions, "body": "部分外购"})
    assert adapter.evaluated_limits(adapter.FIBER, "fiber-1000-1250", [208, 228, 263], {"blowing": "喷吹"}) == [268, 288, 323]
    assert adapter.evaluated_limits(adapter.FIBER, "blanket", [65, 77, 85], {}) == [65, 77, 85]
    assert adapter.calculate(adapter.FIBER, "blanket", {"energy": "650", "output": "10"}) == 65


@pytest.mark.parametrize(("period", "needs_note"), [
    ("2025年", False),
    ("2024-01-01至2024-12-31", False),
    ("2024-01-01至2024-12-30", True),
    ("2024-02-01至2025-01-31", True),
    ("2024-01-01至2025-12-31", True),
    ("", True),
])
def test_fiber_assessment_requires_one_calendar_year(period, needs_note):
    row = "blanket"
    record = assess(_standard(adapter.FIBER), row, {
        row: {"detail": {"energy": "650", "output": "10"}},
    }, confirmed=True, period=period)
    assert record.results[0].grade == "1级"
    assert bool(record.period_note) is needs_note
    if needs_note:
        assert "自然年" in record.period_note and "考核" in record.period_note


@pytest.mark.parametrize("input_mode", ["detail", "direct"])
@pytest.mark.parametrize("component", ["body", "glaze"])
def test_ceramics_partial_purchase_needs_a_resolved_threshold_in_both_paths(input_mode, component):
    row = "earthenware-once-low"
    detail = {"energy": "425", "electricity": "0", "output": "1"}
    entry = {"detail": detail} if input_mode == "detail" else {"value": "425"}
    entry["conditions"] = {"decoration": "有", "body": "无", "glaze": "无", component: "部分外购"}
    with pytest.raises(ValueError, match="部分外购.*暂不能判定"):
        assess(_standard(adapter.CERAMICS), row, {row: entry}, confirmed=True)
