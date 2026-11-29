"""新计算结果的录入核对提示。只读取实际值和适用限值。"""

from collections.abc import Iterable
from decimal import Decimal

from uebench.domain.models import parse_decimal


COAL_CHECK = "核对电量是否按 kW·h 输入（1 MW·h = 1000 kW·h），并确认入选原煤量按吨填报且与电量属于同一统计期。"
COKE_CHECK = "核对各项折标能量是否按 kgce 输入、干全焦产量是否按吨填报，以及输出能量和回收热量是否重复扣除。"
CEMENT_CHECK = "核对本线合格产量是否按吨填报，并检查能源计量单位、熟料统计边界和扣除量是否与本线同一统计期对应。"


def _number(value: Decimal | str | None) -> Decimal | None:
    try:
        return parse_decimal(value, field_name="结果")
    except (ValueError, TypeError):
        return None


def _at_least_thousand_times(value: Decimal, reference: Decimal) -> bool:
    # 只在指数相差恰好 3 时需要比较有效数字。移位不依赖 Decimal 环境，也不改原值。
    digits_apart = value.adjusted() - reference.adjusted()
    if digits_apart != 3:
        return digits_apart > 3
    _, digits, exponent = value.as_tuple()
    return Decimal((0, digits, exponent - 3)) >= reference


def quantity_check(
    actual: Decimal | str | None, limits: Iterable[Decimal | str | None], unit: str, check: str,
) -> str:
    """用有效限值的千倍差辨识明显录入疑点。该倍数仅适用于界面提示。"""
    value = _number(actual)
    if value is None or value.is_zero():
        return ""
    applicable = [limit for raw in limits if (limit := _number(raw)) is not None and limit > 0]
    if not applicable:
        return ""
    if _at_least_thousand_times(value.copy_abs(), max(applicable)):
        comparison = ("的绝对值至少是" if value < 0 else "至少是") + "最大有效限值的 1000 倍"
    elif value > 0 and _at_least_thousand_times(min(applicable), value):
        comparison = "不超过最小有效限值的千分之一"
    else:
        return ""
    return f"数据核对：本项结果 {value} {unit} {comparison}。{check}"
