"""GB 30185—2025 铝（塑）复合板按生产线归集的明细核算。"""

from collections.abc import Mapping
from decimal import Decimal, DecimalException, localcontext

from .models import Scalar, parse_decimal
from .numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


STANDARD_ID = "gb-30185-2025"
_FIELDS = (
    ("energy", "按所选统计边界归集的能源折标合计（kgce）"),
    ("output", "该生产线合格产品实际面积（m²）"),
)


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    # 候选规则中的各产品行共用同一组明细字段。
    return list(_FIELDS) if standard_id == STANDARD_ID else []


def shared_fields(standard_id: str, group: str) -> tuple[str, ...]:
    return ()


def field_rules(standard_id, row_key, key, kind):
    if standard_id != STANDARD_ID or kind != "detail":
        return {}
    return {"domain": "positive" if key == "output" else "nonnegative"}


def calculate(standard_id: str, row_key: str, data: Mapping[str, Scalar]) -> Decimal:
    input_fields = fields(standard_id, row_key)
    if not input_fields:
        raise ValueError("所选产品没有明细核算")
    values = {}
    for key, label in input_fields:
        value = parse_decimal(data.get(key), field_name=label)
        if value < 0:
            raise ValueError(f"{label}不能为负数")
        if key == "output" and value == 0:
            raise ValueError(f"{label}必须大于0")
        values[key] = value

    try:
        with localcontext(PROFILE.decimal_context()):
            # 式（2）以万平方米计量，录入面积以平方米计量。
            area = values["output"] / 10_000
            if area <= 0:
                raise ValueError("合格产品实际产量或折算产量必须大于0")
            return values["energy"] / area
    except DecimalException as exc:
        raise ValueError("输入超出明细核算数值范围") from exc
