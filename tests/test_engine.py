from datetime import date
from decimal import Decimal, localcontext

import pytest

from uebench.application.industry_benchmark import evaluate_metric
from uebench.domain.engine import EvaluationEngine, EvaluationValidationError, ExpressionEvaluator
from uebench.domain.models import (
    ComparisonDirection,
    Condition,
    DataType,
    EnergyLine,
    EvaluationRequest,
    Expression,
    Grade,
    InputDefinition,
    InputMode,
    InputValue,
    ProductionLine,
    PublicationStatus,
    StandardDefinition,
    ThresholdSet,
)


from .support.standards import constant, make_standard


@pytest.mark.parametrize(
    ("actual", "expected"),
    [
        ("10", Grade.LEVEL_1),
        ("10.0001", Grade.LEVEL_2),
        ("20", Grade.LEVEL_2),
        ("20.0001", Grade.LEVEL_3),
        ("30", Grade.LEVEL_3),
        ("30.0001", Grade.NOT_QUALIFIED),
    ],
)
def test_lte_grade_boundaries(actual: str, expected: Grade) -> None:
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 1),
        standard_id="gb-00000-2026",
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value=actual, unit="kgce/t")},
    )
    result = EvaluationEngine().evaluate(make_standard(), request)
    assert result.results[0].grade is expected


@pytest.mark.parametrize(
    ("direction", "limits", "actual", "expected", "comparisons"),
    [
        (ComparisonDirection.LTE, ("10", None, "30"), "10", Grade.LEVEL_1, [True]),
        (ComparisonDirection.LTE, ("10", None, "30"), "10.000000001", Grade.LEVEL_3, [False, True]),
        (ComparisonDirection.LTE, ("10", None, "30"), "30.000000001", Grade.NOT_QUALIFIED, [False, False]),
        (ComparisonDirection.GTE, ("30", "20", "10"), "30", Grade.LEVEL_1, [True]),
        (ComparisonDirection.GTE, ("30", "20", "10"), "29.999999999", Grade.LEVEL_2, [False, True]),
        (ComparisonDirection.GTE, ("30", "20", "10"), "9.999999999", Grade.NOT_QUALIFIED, [False, False, False]),
    ],
)
def test_formal_and_trial_full_value_boundaries(direction, limits, actual, expected, comparisons):
    standard = make_standard(comparison=direction)
    level_1, level_2, level_3 = limits
    indicator = standard.products[0].indicators[0]
    indicator.thresholds = ThresholdSet(
        level_1=constant(level_1), level_2=None if level_2 is None else constant(level_2),
        level_3=constant(level_3),
    )
    request = EvaluationRequest(
        evaluation_date=standard.effective_date, standard_id=standard.id, product_id="product",
        input_mode=InputMode.DIRECT, inputs={"actual": InputValue(value=actual, unit=indicator.unit)},
    )
    row = {"metric": indicator.name, "limits": limits, "comparison": direction.value}
    with localcontext() as ambient:
        ambient.prec = 2
        formal = EvaluationEngine().evaluate(standard, request).results[0]
        trial_actual, trial_limits, trial_grade = evaluate_metric(row, actual)
    assert formal.grade is trial_grade is expected
    assert formal.actual_value == Decimal(trial_actual) == Decimal(actual)
    assert trial_limits == list(limits)
    assert [step.value for step in formal.calculation_trace if step.operation == "grade_comparison"] == comparisons


def test_detail_formula_matches_direct_result() -> None:
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id="gb-00000-2026",
        product_id="product",
        input_mode=InputMode.DETAIL,
        inputs={
            "total": InputValue(value="150", unit="kgce"),
            "production": InputValue(value="10", unit="t"),
        },
    )
    result = EvaluationEngine().evaluate(make_standard(), request)
    assert result.results[0].actual_value == Decimal("15")
    assert result.results[0].grade is Grade.LEVEL_2
    assert result.results[0].calculation_trace


def test_detail_formula_can_use_energy_and_production_ledgers() -> None:
    standard = make_standard()
    indicator = standard.products[0].indicators[0]
    # The fixture's default product inputs are required for its original
    # formula; this variant intentionally uses the generated ledger keys
    # instead, so those alternative raw inputs are optional.
    for definition in standard.products[0].input_definitions:
        definition.required = False
    indicator.detail_formula = Expression(
        op="per_unit",
        args=[
            Expression(op="input", input_key="energy.total_standard_coal"),
            Expression(op="input", input_key="production.total_equivalent"),
        ],
    )
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DETAIL,
        inputs={},
        energy_lines=[
            EnergyLine(
                line_id="e1",
                energy_name="电力",
                amount="100",
                unit="kWh",
                standard_coal_coefficient="0.1229",
                coefficient_unit="kgce/kWh",
            ),
            EnergyLine(
                line_id="e2",
                energy_name="外供蒸汽",
                direction="output",
                amount="2.29",
                unit="t",
                standard_coal_coefficient="1",
                coefficient_unit="kgce/t",
            ),
        ],
        production_lines=[
            ProductionLine(line_id="p1", product_name="合格品", quantity="1", unit="t")
        ],
    )
    result = EvaluationEngine().evaluate(standard, request)
    assert result.results[0].actual_value == Decimal("10.0000")
    assert result.results[0].grade is Grade.LEVEL_1
    assert any(step.operation == "energy_line" for step in result.results[0].calculation_trace)


def test_before_effective_date_is_blocked() -> None:
    request = EvaluationRequest(
        evaluation_date=date(2026, 1, 31),
        standard_id="gb-00000-2026",
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="10", unit="kgce/t")},
    )
    with pytest.raises(EvaluationValidationError, match="早于标准实施日期"):
        EvaluationEngine().evaluate(make_standard(), request)


def test_reviewed_rules_are_blocked_until_published() -> None:
    standard = make_standard().model_copy(update={"publication_status": PublicationStatus.REVIEWED})
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="10", unit="kgce/t")},
    )
    with pytest.raises(EvaluationValidationError, match="只有 published"):
        EvaluationEngine().evaluate(standard, request)


def test_wrong_unit_returns_incomplete_results() -> None:
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id="gb-00000-2026",
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="10", unit="kWh/t")},
    )
    result = EvaluationEngine().evaluate(make_standard(), request)
    assert result.results[0].grade is Grade.INCOMPLETE
    assert "单位应为" in result.results[0].warnings[0]


def test_required_product_level_input_is_not_skipped_in_direct_mode() -> None:
    standard = make_standard()
    standard.products[0].input_definitions.append(
        InputDefinition(key="mandatory-condition", label="必填条件", unit="1", modes=[InputMode.DIRECT])
    )
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="10", unit="kgce/t")},
    )
    result = EvaluationEngine().evaluate(standard, request)
    assert result.results[0].grade is Grade.INCOMPLETE
    assert "mandatory-condition" in result.results[0].warnings[0]


def test_zero_production_yields_incomplete() -> None:
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id="gb-00000-2026",
        product_id="product",
        input_mode=InputMode.DETAIL,
        inputs={
            "total": InputValue(value="150", unit="kgce"),
            "production": InputValue(value="0", unit="t"),
        },
    )
    result = EvaluationEngine().evaluate(make_standard(), request)
    assert result.results[0].grade is Grade.INCOMPLETE
    assert "产量不能为零" in result.results[0].warnings[0]


def test_energy_coefficient_denominator_mismatch_returns_incomplete() -> None:
    standard = make_standard()
    indicator = standard.products[0].indicators[0]
    indicator.detail_formula = Expression(
        op="per_unit",
        args=[
            Expression(op="input", input_key="energy.total_standard_coal"),
            Expression(op="input", input_key="production.total_equivalent"),
        ],
    )
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DETAIL,
        inputs={},
        energy_lines=[
            EnergyLine(
                line_id="e1",
                energy_name="电力",
                amount="100",
                unit="kWh",
                standard_coal_coefficient="0.1229",
                coefficient_unit="kgce/t",
            )
        ],
        production_lines=[ProductionLine(line_id="p1", product_name="合格品", quantity="1", unit="t")],
    )
    result = EvaluationEngine().evaluate(standard, request).results[0]
    assert result.grade is Grade.INCOMPLETE
    assert "分母" in result.warnings[0]


def test_mixed_production_units_return_incomplete() -> None:
    standard = make_standard()
    indicator = standard.products[0].indicators[0]
    indicator.detail_formula = Expression(
        op="per_unit",
        args=[
            Expression(op="input", input_key="energy.total_standard_coal"),
            Expression(op="input", input_key="production.total_equivalent"),
        ],
    )
    request = EvaluationRequest(
        evaluation_date=date(2026, 2, 2),
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DETAIL,
        inputs={},
        energy_lines=[EnergyLine(
            line_id="e1", energy_name="燃料", amount="100", unit="kgce",
            standard_coal_coefficient="1", coefficient_unit="kgce/kgce",
        )],
        production_lines=[
            ProductionLine(line_id="p1", product_name="产品A", quantity="1", unit="t"),
            ProductionLine(line_id="p2", product_name="产品B", quantity="1", unit="kg"),
        ],
    )
    result = EvaluationEngine().evaluate(standard, request).results[0]
    assert result.grade is Grade.INCOMPLETE
    assert "单位不一致" in result.warnings[0]


def test_piecewise_and_decimal_rounding() -> None:
    expression = Expression(
        op="piecewise",
        cases=[
            {
                "condition": Condition(op="lte", field="temperature", value="0"),
                "expression": constant("1.000"),
                "label": "低温",
            },
            {
                "condition": Condition(op="gt", field="temperature", value="0"),
                "expression": Expression(
                    op="add",
                    args=[constant("1"), Expression(op="input", input_key="delta")],
                    round_places=3,
                    rounding={
                        "stage": "intermediate",
                        "mode": "ROUND_HALF_UP",
                        "purpose": "business-explicit",
                        "source": "synthetic test rule: explicit 3-place rounding",
                    },
                ),
                "label": "高温",
            },
        ],
    )
    context = type("Context", (), {"require": lambda self, key: {"temperature": "5", "delta": "0.0055"}[key]})()
    trace = []
    result = ExpressionEvaluator().evaluate(expression, context, trace)
    assert result == Decimal("1.006")


def test_numeric_string_condition_is_compared_as_decimal() -> None:
    expression = Expression(
        op="piecewise",
        cases=[
            {
                "condition": Condition(op="eq", field="grade", value="1"),
                "expression": constant("10"),
            }
        ],
        default=constant("20"),
    )
    context = type("Context", (), {"require": lambda self, key: {"grade": Decimal("1.0")}[key]})()
    assert ExpressionEvaluator().evaluate(expression, context, []) == Decimal("10")


def test_float_is_rejected() -> None:
    with pytest.raises((TypeError, ValueError)):
        InputValue(value=1.5, unit="kgce/t")
