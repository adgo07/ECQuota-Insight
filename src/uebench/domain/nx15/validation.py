"""产业明细计算中的共用输入校验。"""

from decimal import Decimal


def require_positive(value: Decimal, label: str) -> Decimal:
    if value <= 0:
        raise ValueError(f"{label}须大于0")
    return value
