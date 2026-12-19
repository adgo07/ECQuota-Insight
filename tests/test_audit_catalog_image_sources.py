"""Source-table checks for catalogue definitions and their candidate trial rules."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from uebench.application.evaluation_support import supports_formal_evaluation
from uebench.application.industry_benchmark import evaluate_metric, load_rules
from uebench.domain.engine import EvaluationEngine, EvaluationValidationError
from uebench.domain.grading import grade_value
from uebench.domain.models import (
    ComparisonDirection, EvaluationRequest, Grade, InputMode, InputValue, LifecycleStatus,
    PublicationStatus, StandardDefinition, StandardSelectionMode,
)


DEFINITIONS = Path(__file__).resolve().parents[1] / "data" / "definitions"


def source_definition(standard_id):
    return StandardDefinition.model_validate_json((DEFINITIONS / f"{standard_id}.json").read_bytes())


def source_indicator(standard, product_id):
    return next(product for product in standard.products if product.id == product_id).indicators[0]


@pytest.mark.parametrize(("standard_id", "published", "effective"), [
    ("gb-36887-2018", "2018-11-19", "2019-12-01"),
    ("gb-36890-2018", "2018-11-19", "2019-12-01"),
    ("gb-40877-2021", "2021-10-11", "2022-11-01"),
    ("gb-40878-2021", "2021-10-11", "2022-11-01"),
])
def test_draft_catalog_dates_match_the_cover(standard_id, published, effective):
    definition = source_definition(standard_id)
    assert definition.publication_date == date.fromisoformat(published)
    assert definition.effective_date == date.fromisoformat(effective)


def direct_request(standard, product_id, indicator, actual):
    assert indicator.direct_input_key
    return EvaluationRequest(
        evaluation_date=date(2024, 12, 1), standard_id=standard.id, product_id=product_id,
        input_mode=InputMode.DIRECT,
        selection_mode=(StandardSelectionMode.HISTORICAL if standard.lifecycle_status == LifecycleStatus.OBSOLETE
                        else StandardSelectionMode.CURRENT),
        inputs={indicator.direct_input_key: InputValue(value=actual, unit=indicator.unit)},
    )


@pytest.mark.parametrize(("standard_id", "product_id", "trial_key", "unit", "limits", "boundary", "next_grade"), [
    # GB 25323 §4.1.1, table 1, printed p.2/PDF p.6: copper concentrate to blister copper.
    ("gb-25323-2023", "manual-candidate-1", "copper-concentrate-blister", "kgce/t", ("100", "125", "175"), "100", Grade.LEVEL_2),
    # GB 29448 §4.1, table 1, printed p.1/PDF p.5: magnesium reduction-distillation, full process.
    ("gb-29448-2022", "gb_29448-2022-sponge-titanium-full", "sponge-full", "kgce/t", ("4400", "4820", "5080"), "4400", Grade.LEVEL_2),
    # GB 31823 §4, table 1, printed p.2/PDF p.4: comparable energy for a container terminal.
    ("gb-31823-2021", "container-terminal", "container", "tce/10^4TEU", ("24", "28", "45"), "24", Grade.LEVEL_2),
    # GB 36887 §5, table 2, printed p.3/PDF p.5: DMF recovery, separately metered.
    ("gb-36887-2018", "dmf-recovery", "dmf", "kgce/tdmf", ("350", "380", "500"), "350", Grade.LEVEL_2),
    # GB 36890 §4, tables 1–3, printed p.2/PDF p.4: one firing at exactly 1280 °C,
    # ordinary daily porcelain, no decorating/plating or purchased-body/glaze adjustment.
    ("gb-36890-2018", "daily-porcelain-single-le1280", "porcelain-once-low", "kgce/t", ("500", "630", "740"), "500", Grade.LEVEL_2),
    # GB 40877 §4, table 1, printed p.2/PDF p.4: 1000/1200/1250°C spun fibers.
    ("gb-40877-2021", "aluminosilicate-fiber-1000-1250", "fiber-1000-1250", "kgce/t", ("208", "228", "263"), "208", Grade.LEVEL_2),
    # GB 40878 §4, table 1, printed p.1/PDF p.3: oxidation from glucose, shared 1/2 threshold.
    ("gb-40878-2021", "glucose-catalytic-oxidation", "glucose-oxidation", "kgce/t", ("156", "156", "160"), "156", Grade.LEVEL_3),
])
def test_catalog_source_limit_boundary_and_evaluation_isolation(
    standard_id, product_id, trial_key, unit, limits, boundary, next_grade,
):
    definition = source_definition(standard_id)
    indicator = source_indicator(definition, product_id)
    assert indicator.unit == unit
    assert indicator.comparison is ComparisonDirection.LTE
    assert not supports_formal_evaluation(definition)
    candidate, _ = load_rules(definition)
    trial = next(row for row in candidate["rows"] if row["key"] == trial_key)
    assert tuple(trial["limits"]) == limits

    thresholds = {f"LEVEL_{level}": Decimal(getattr(indicator.thresholds, f"level_{level}").value)
                  for level in (1, 2, 3)}
    assert list(thresholds.values()) == [Decimal(value) for value in limits]
    engine = EvaluationEngine()
    conditions = {
        "container": {"scope": "非自动化专业集装箱码头"},
        "porcelain-once-low": {"decoration": "无", "body": "无", "glaze": "无"},
        "fiber-1000-1250": {"blowing": "甩丝"},
    }.get(trial_key)
    for value, expected in ((Decimal(boundary), Grade.LEVEL_1),
                            (Decimal(boundary) + Decimal("0.000000001"), next_grade)):
        assert evaluate_metric(trial, str(value), standard_id=standard_id, conditions=conditions)[2] is expected
        request = direct_request(definition, product_id, indicator, str(value))
        if definition.publication_status is PublicationStatus.DRAFT:
            # The direct domain evaluator rejects drafts. Isolate the table comparison.
            with pytest.raises(EvaluationValidationError, match="published"):
                engine.evaluate(definition, request)
            assert grade_value(value, thresholds, indicator.comparison) is expected
        else:
            result = engine.evaluate(definition, request).results[0]
            assert result.grade is expected
            assert result.corrected_thresholds == thresholds


def test_historical_sulfuric_acid_signed_existing_limit_is_available_for_trial():
    # GB 29141—2012 §4.1–4.3, tables 1–3, printed p.2/PDF p.4. Sulfur feed.
    # The three upper limits are application-specific criteria, not three original grades.
    definition = source_definition("gb-29141-2012")
    assert definition.lifecycle_status is LifecycleStatus.OBSOLETE
    assert "GB 29141-2024" in definition.replaced_by
    assert not supports_formal_evaluation(definition)
    candidate, _ = load_rules(definition)
    trial_rows = {row["key"]: row for row in candidate["rows"]}

    for product, trial_key, unit, criteria, outside in (
        ("manual-candidate-1", "sulfur-1-energy", "kgce/t", ("-180", "-140", "-115"), "-114.999999999"),
        ("manual-candidate-2", "sulfur-1-electricity", "kWh/t", ("60", "70", "85"), "85.000000001"),
    ):
        indicator = source_indicator(definition, product)
        assert indicator.unit == unit
        assert indicator.comparison is ComparisonDirection.LTE
        assert tuple(str(getattr(indicator.thresholds, f"level_{i}").value) for i in (1, 2, 3)) == criteria
        assert Decimal(criteria[2]) <= Decimal(getattr(indicator.thresholds, "level_3").value)
        assert Decimal(outside) > Decimal(getattr(indicator.thresholds, "level_3").value)
        trial = trial_rows[trial_key]
        assert trial["criterion"] == "限定值"
        assert trial["limits"] == [criteria[2], None, None]
        assert evaluate_metric(trial, criteria[2], standard_id=definition.id)[2] is not Grade.NOT_QUALIFIED
        assert evaluate_metric(trial, outside, standard_id=definition.id)[2] is Grade.NOT_QUALIFIED


@pytest.mark.parametrize(("standard_id", "product_id", "pdf_page", "table"), [
    ("gb-36887-2018", "dmf-recovery", 5, "表2"),
    ("gb-40878-2021", "glucose-catalytic-oxidation", 3, "表1"),
])
def test_catalog_limit_source_points_to_the_original_table(standard_id, product_id, pdf_page, table):
    indicator = source_indicator(source_definition(standard_id), product_id)
    assert any(ref.page == pdf_page and ref.table == table for ref in indicator.source_references)


def test_daily_ceramics_catalog_has_the_bone_or_high_quartz_porcelain_row():
    # GB 36890 §4 tables 1–3, PDF p.4. This is distinct from ordinary daily porcelain.
    definition = source_definition("gb-36890-2018")
    assert any(
        tuple(str(getattr(item.thresholds, f"level_{i}").value) for i in (1, 2, 3)) == ("1040", "1270", "1500")
        for product in definition.products for item in product.indicators
    )


def test_aluminosilicate_fiber_catalog_keeps_blown_fiber_and_natural_year():
    # GB 40877 table 1 footnote a, §6.1.1.3, PDF p.4: 208/228/263 + 60 per grade.
    definition = source_definition("gb-40877-2021")
    indicator = source_indicator(definition, "aluminosilicate-blown-fiber-1000-1250")
    assert tuple(str(getattr(indicator.thresholds, f"level_{i}").value) for i in (1, 2, 3)) == ("268", "288", "323")
    assert any(ref.note and "一个自然年" in ref.note for ref in indicator.source_references)
