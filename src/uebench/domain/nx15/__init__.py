"""分标准的单位产品能耗计算与适用范围校验。"""

from decimal import Decimal


def scale_detail_quantity(value: Decimal, scale: Decimal) -> Decimal:
    """明细关联只做单位换算，保留原计量值所有有效数字。"""
    if scale == 1:
        return value
    if scale == 1000:
        # MW·h 转 kW·h。普通乘法会在第 28 位截短，导致同一计量值无法全值核对。
        sign, digits, exponent = value.as_tuple()
        return Decimal((sign, digits + (0, 0, 0), exponent))
    raise ValueError("未登记该明细单位的换算倍率")
