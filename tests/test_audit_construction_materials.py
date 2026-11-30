"""Independent source-text cases for the ten trial building-material standards."""

from decimal import Decimal
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess
from uebench.domain.models import StandardDefinition


DEFINITIONS = Path(__file__).resolve().parents[1] / "data" / "definitions"


def trial(standard_id, group, entries, *, period="2025年"):
    standard = StandardDefinition.model_validate_json((DEFINITIONS / f"{standard_id}.json").read_bytes())
    return assess(standard, group, entries, confirmed=True, period=period)


def metric(result, actual, limits, grade):
    assert Decimal(result.actual) == Decimal(actual)
    assert [Decimal(value) if value is not None else None for value in result.limits] == [
        Decimal(value) if value is not None else None for value in limits
    ]
    assert result.grade == grade


def test_ready_mixed_concrete_separate_indicators_and_seasonal_volume():
    # GB 36888 §6.3, table 1. 1000 + 1.1 × 400 = 1440 m³; plain volume would give 0.72.
    results = trial("gb-36888-2018", "concrete", {
        "production": {"detail": {"total": "1008.00", "normal_output": "1000", "winter_output": "400"}},
        "transport": {"value": "2.650000001"},
    }).results
    metric(results[0], "0.70", ("0.30", "0.70", "1.10"), "2级")
    metric(results[1], "2.650000001", ("1.85", "2.65", "2.90"), "3级")


@pytest.mark.parametrize(("period", "needs_note"), [("2025年", False), ("2025-04-01至2026-03-31", False),
    ("2025-04-01至2026-03-30", True), ("2025年第一季度", True), ("", True)])
def test_ready_mixed_concrete_short_or_unverified_period_is_trial_only(period, needs_note):
    # GB 36888 §6.2.2 requires at least one year for assessment, not for a trial comparison.
    record = trial("gb-36888-2018", "concrete", {
        "production": {"value": "0.30"}, "transport": {"value": "1.85"},
    }, period=period)
    assert len(record.results) == 2
    assert bool(record.period_note) is needs_note
    if needs_note:
        assert "一年" in record.period_note and "考核" in record.period_note


def test_cement_products_compare_full_value_after_dividing_by_same_product_volume():
    # GB 38263 §6.3.3, table 1 row 7. 12500.00001 / 1000 = 12.50000001.
    result = trial("gb-38263-2019", "precast-lining-segment", {
        "precast-lining-segment": {"detail": {"total": "12500.00001", "output": "1000"}},
    }).results[0]
    metric(result, "12.50000001", ("12.5", "15.0", "21.0"), "2级")


@pytest.mark.parametrize(("purity", "moisture", "expected", "grade"), [
    ("94", "5", "37.3331", "2级"),
    ("69.5", "31", "9.8211", "1级"),
])
def test_gypsum_uses_industrial_product_type_after_grid_or_outside_correction(purity, moisture, expected, grade):
    # GB 33654 §7.1, table B.1 and table 1. (2000 + 122.9) / 50 = 42.458.
    result = trial("gb-33654-2017", "gypsum-plaster", {"gypsum-plaster": {"detail": {
        "heat": "58616000", "electricity": "1000", "output": "50",
        "type_coefficient": "0.95", "purity_percent": purity, "moisture_percent": moisture,
    }}}).results[0]
    metric(result, expected, ("30", "39", "43"), grade)


@pytest.mark.parametrize(("row", "detail", "actual", "limits", "grade"), [
    ("dense-fused-alumina", {"electricity": "12000.000005", "output": "5"},
     "2400.000001", ("2300", "2400", "2600"), "3级"),
    ("sintered-corundum", {"natural_gas": "750", "other_energy": "105.275", "output": "5"},
     "203.20", ("94", "109", "202"), "未达3级"),
])
def test_corundum_uses_difference_between_fused_electricity_and_sintered_energy(row, detail, actual, limits, grade):
    # GB 36892 §6.2, tables 1–2. 750 × 1.2143 + 105.275 = 1016 kgce.
    result = trial("gb-36892-2018", row, {row: {"detail": detail}}).results[0]
    metric(result, actual, limits, grade)


@pytest.mark.parametrize(("glass_product", "limits", "grade"), [
    ("glass-external", ("360", "425", "480"), "3级"),
    ("glass-internal", ("520", "635", "730"), "1级"),
])
def test_cellular_glass_keeps_purchase_and_onsite_fused_glass_limits_separate(glass_product, limits, grade):
    # GB 30526 table 2 and §6.2.2.2, 2250 / 5 = 450 kgce/t.
    result = trial("gb-30526-2019", glass_product, {
        glass_product: {"detail": {"total": "2250", "output": "5"}},
    }).results[0]
    metric(result, "450", limits, grade)


def test_wall_material_1080_requires_correction_but_exactly_1000m_does_not():
    # GB 30526 §6.1.4.2–3. Temperature is inclusive; altitude is exclusive.
    detail = {"coal": "400", "electricity": "45", "gas": "35", "oil": "20", "output": "10",
              "hard_material_percent": "0", "altitude_m": "1000", "firing_temperature": "1079.999"}
    row = "hollow-masonry"
    result = trial("gb-30526-2019", row, {row: {"detail": detail}}).results[0]
    metric(result, "50", ("47", "50", "55"), "2级")
    with pytest.raises(ValueError, match="需要修正"):
        trial("gb-30526-2019", row, {row: {"detail": {**detail, "firing_temperature": "1080"}}})


def test_wall_material_combined_corrections_require_a_fully_corrected_direct_value():
    row = "solid-masonry"
    detail = {
        "coal": "400", "electricity": "45", "gas": "35", "oil": "20", "output": "10",
        "hard_material_percent": "0.0001", "altitude_m": "1000.0001", "firing_temperature": "1080",
    }
    with pytest.raises(ValueError, match="需破碎硬质原料占比、厂址海拔、最高烧成温度"):
        trial("gb-30526-2019", row, {row: {"detail": detail}})
    # A verified corrected number uses the same Table 1 limits as the unadjusted detail path.
    result = trial("gb-30526-2019", row, {row: {"value": "51.000000001"}}).results[0]
    metric(result, "51.000000001", ("44", "46", "51"), "未达3级")


@pytest.mark.parametrize(("purity", "moisture", "expected"), [
    ("70", "1", "37.96"),
    ("100", "30", "-8.1"),
    ("69.999", "1.5", "37.29024"),
    ("92.5", "0.999", "32.56134"),
])
def test_gypsum_table_edges_and_single_axis_outside_values(purity, moisture, expected):
    row = "gypsum-plaster"
    # 30 kgce/t at reference conditions. In-range integer points use B.1,
    # while either axis outside the table uses formula (4), even with a fractional other axis.
    entry = {row: {"detail": {
        "heat": "879240", "electricity": "0", "output": "1", "type_coefficient": "1.00",
        "purity_percent": purity, "moisture_percent": moisture,
    }}}
    if Decimal(expected) < 0:
        with pytest.raises(ValueError, match="负的可比综合能耗"):
            trial("gb-33654-2017", row, entry)
        return
    grade = "1级" if Decimal(expected) <= 30 else "2级"
    metric(trial("gb-33654-2017", row, entry).results[0], expected, ("30", "39", "43"), grade)


def test_ceramic_thickness_changes_limits_while_energy_uses_unfolded_area():
    # GB 21252 tables 2–3, §6.2, factor 0.4 × 1 + 0.6 × 1.40 = 1.24.
    # Heat/fuel/electricity contribute 620 + 341.2 + 12.29 = 973.49 kgce for 100 m².
    row = "ceramic-board"
    result = trial("gb-21252-2023", row, {row: {
        "detail": {"fuel_heat": "18170712", "purchased_heat": "10000000", "electricity": "100", "output": "100"},
        "conditions": {"lt15": "40", "15to18": "0", "18to20": "0", "20to25": "60", "25to30": "0", "ge30": "0"},
    }}).results[0]
    metric(result, "9.7349", ("7.44", "10.788", "16.368"), "2级")


def test_ceramic_reported_percentages_must_cover_exactly_the_same_total_output():
    # GB 21252 table 2. Positive output in a second disjoint bin cannot be added to 100%.
    row = "ceramic-board"
    with pytest.raises(ValueError, match="等于100%"):
        trial("gb-21252-2023", row, {row: {
            "value": "6.0",
            "conditions": {"lt15": "100", "15to18": "0", "18to20": "0", "20to25": "0",
                           "25to30": "0", "ge30": "0.000000000000000000000000001"},
        }})


def test_auto_glass_limit_and_main_fuel_corrections_are_independent():
    # GB 21340 tables 1, 2, 6, 7 and §7.2.1: 500 t/d, 85%, 20 d,
    # thickness half at 1.8 mm and half > 4 mm, Fe half at 0.45% and half at 1%.
    # Vc = 1.1 × 1.4 × 1.2 × 1.1 = 2.0328, fuel 1260 / (1.05 × 1.20) = 1000.
    row = "auto-flat-eq-500"
    result = trial("gb-21340-2019", row, {row: {
        "detail": {"main_fuel": "1260", "other_energy": "1000", "kiln_factor": "1.05", "fuel_factor": "1.20",
                   "output": "100"},
        "conditions": {"vehicle_share": "90", "capacity_use": "85", "abnormal_days": "20", "lt1_6": "0",
                       "1_6to1_8": "50", "gt1_8to2_1": "0", "gt2_1to3": "0", "gt3to4": "0", "gt4": "50",
                       "lt0_45": "0", "0_45to1": "50", "ge1": "50"},
    }}).results[0]
    metric(result, "20", ("19.3116", "23.3772", "28.4592"), "2级")


def test_wool_both_existing_criteria_and_coke_denominator_without_product_factor():
    # GB 30183 table 1, tables 4–5, §5.3.2–3. Denominators 61 t (19+20+22) and 60 t (20+20+20).
    output = {f"{product}_{acidity}": "0" for product in ("bulk", "board", "strip")
              for acidity in ("le1_4", "gt1_4to1_6", "gt1_6to1_8", "gt1_8")}
    output.update(bulk_le1_4="24", board_gt1_4to1_6="20", strip_gt1_8="16")
    results = trial("gb-30183-2013", "existing", {
        "comparable-energy--existing": {"detail": {**output, "total": "29890.0"}},
        "comparable-coke--existing": {"detail": {**output, "total": "15600.00000006"}},
    }).results
    metric(results[0], "490", ("490", None, None), "符合限定值")
    metric(results[1], "260.000000001", ("260", None, None), "未达到限定值")


def test_membrane_converts_mixed_thickness_to_a_thousand_square_metres():
    # GB 30184 §5.2, table 1, table A.1. 0.67 × 250 + 500 + 1.33 × 250 = 1000 m².
    # 6154680 kJ = 210 kgce plus 12.29 kgce electricity; exceeds the existing criterion.
    row = "self-adhesive-carrier--existing"
    result = trial("gb-30184-2013", row, {row: {"detail": {
        "fuel_heat": "6154680", "electricity": "100", "area2": "250", "area3": "500", "area4": "250",
    }}}).results[0]
    metric(result, "222.29", ("220", None, None), "未达到限定值")
    assert "千平方米" in result.unit


@pytest.mark.parametrize(("period", "needs_note"), [("2025年第二季度", False), ("2025年下半年", False),
    ("2025年", False), ("2025-04-01至2025-06-30", False), ("2025-04-01至2025-06-29", True),
    ("2025年4月", True), ("", True)])
def test_membrane_other_or_unverified_period_does_not_support_standard_compliance(period, needs_note):
    # GB 30184 §5.1.2.3 specifies quarterly, half-yearly and annual values.
    row = "self-adhesive-no-carrier--existing"
    record = trial("gb-30184-2013", row, {row: {"value": "130"}}, period=period)
    assert len(record.results) == 1
    assert bool(record.period_note) is needs_note
    if needs_note:
        assert "季度" in record.period_note and "结论" in record.period_note


@pytest.mark.parametrize(("row", "detail", "actual", "limits", "grade"), [
    ("sintered-mullite", {"natural_gas": "500", "gas_factor": "1.3", "other_energy": "25.000005", "output": "5"},
     "135.000001", ("94", "135", "252"), "3级"),
    ("fused-mullite", {"electricity": "7000", "output": "5"}, "1400", ("1320", "1400", "1600"), "2级"),
])
def test_mullite_measured_gas_factor_and_inclusive_fused_electricity_boundary(row, detail, actual, limits, grade):
    # GB 36891 table 1 prefers the measured heat value. Tables 1–2 and §6.2 keep units distinct.
    result = trial("gb-36891-2018", row, {row: {"detail": detail}}).results[0]
    metric(result, actual, limits, grade)
