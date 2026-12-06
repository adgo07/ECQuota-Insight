"""正式评价和指标试算共用的全值判级。"""

from collections.abc import Mapping
from decimal import Decimal

from .models import CalculationStep, ComparisonDirection, Grade
from .numeric import ECQUOTA_FULL_VALUE_BEHAVIOR_VERSION


def format_comparison_operand(value: Decimal) -> str:
    """Format a Decimal without changing its value or showing insignificant zeros."""
    formatted = format(value, "f")
    return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted


def grade_value(
    actual: Decimal,
    thresholds: Mapping[str, Decimal],
    comparison: ComparisonDirection,
    *,
    trace: list[CalculationStep] | None = None,
    unit: str | None = None,
    numeric_behavior_version: str = ECQUOTA_FULL_VALUE_BEHAVIOR_VERSION,
) -> Grade:
    """按适用等级的顺序比较 Decimal 全值，可记录每次比较。"""
    predicate = (lambda left, right: left <= right) if comparison is ComparisonDirection.LTE else (
        lambda left, right: left >= right
    )
    relation = "<=" if comparison is ComparisonDirection.LTE else ">="

    for key, grade in (
        ("LEVEL_1", Grade.LEVEL_1),
        ("LEVEL_2", Grade.LEVEL_2),
        ("LEVEL_3", Grade.LEVEL_3),
    ):
        threshold = thresholds.get(key)
        if threshold is None:
            continue
        matched = predicate(actual, threshold)
        if trace is not None:
            trace.append(
                CalculationStep(
                    sequence=len(trace) + 1,
                    label=f"{grade.value}等级判定比较",
                    operation="grade_comparison",
                    expression=(
                        f"numeric_behavior={numeric_behavior_version}; "
                        f"{format_comparison_operand(actual)} {relation} "
                        f"{format_comparison_operand(threshold)}"
                    ),
                    value=matched,
                    unit=unit,
                )
            )
        if matched:
            return grade
    return Grade.NOT_QUALIFIED
