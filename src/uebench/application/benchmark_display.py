"""对标快照的展示语义；只说明已保存的结论与限值。"""
from decimal import Decimal, DecimalException, localcontext

from uebench.application.scientific_symbols import display_unit
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


# 所有渠道的结论同时保留原有文字，色彩用于辅助扫读。
RESULT_INK = {"achieved": "#175743", "graded": "#204D70", "third": "#805500", "exceeded": "#A6252C", "neutral": "#334C62"}
RESULT_FILL = {"achieved": "#E7F3EF", "graded": "#E8F1F8", "third": "#FFF1CB", "exceeded": "#FCEBEC", "neutral": "#EAF0F5"}


def result_tone(grade):
    if grade.startswith(("未达", "超出")):
        return "exceeded"
    if grade == "1级" or grade.startswith("符合"):
        return "achieved"
    if grade == "3级":
        return "third"
    if grade == "2级":
        return "graded"
    return "neutral"


def threshold_gap(item):
    """有分级时对照相邻更优档，最高档对照本档；单项要求沿用原名。"""
    if item.comparison not in {"lte", "gte"} or result_tone(item.grade) == "neutral":
        return ""
    available = [(n, v) for n, v in enumerate(item.limits, 1) if v is not None]
    if not available:
        return ""
    if item.criterion:
        if len(available) != 1:
            return ""
        _, limit = available[0]
        label = item.criterion
    else:
        index, limit = available[-1]
        if item.grade in {"1级", "2级", "3级"}:
            level = int(item.grade[0])
            if level not in dict(available):
                return ""
            index, limit = next(((n, v) for n, v in reversed(available) if n < level),
                                (level, dict(available)[level]))
        label = f"{index}级限值"
    return limit_difference(item.actual, limit, label, item.unit)


def limit_difference(value, limit, label, unit):
    unit = display_unit(unit)
    try:
        with localcontext(PROFILE.decimal_context()):
            actual, target = Decimal(value), Decimal(limit)
            if not (actual.is_finite() and target.is_finite()):
                return ""
            delta = (actual - target).copy_abs()
    except (ValueError, DecimalException):
        return ""
    if actual == target:
        return f"实际值等于{label}（{limit} {unit}）"
    direction = "高于" if actual > target else "低于"
    with localcontext(PROFILE.decimal_context()):
        displayed = format(delta, ".6g")
    qualifier = "约 " if Decimal(displayed) != delta else ""
    return f"实际值{direction}{label}（{limit} {unit}）{qualifier}{displayed} {unit}"
