"""将填报明细换算为既有指标入口所需的十进制参数。"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from functools import cache, reduce
from operator import mul

from .models import parse_decimal
from .numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


@dataclass(frozen=True, slots=True)
class BasicInput:
    label: str
    unit: str = ""
    minimum: str | Decimal | None = "0"
    maximum: str | Decimal | None = None
    allow_zero: bool = True
    reference: str | None = None
    scale: str | Decimal = "1"
    choices: tuple[tuple[str, str], ...] = ()
    allow_manual_fallback: bool = True
    default: str | Decimal | None = None

    @property
    def caption(self):
        return f"{self.label}（{self.unit}）" if self.unit else self.label


@dataclass(frozen=True, slots=True)
class EnergyFactor:
    """标准明确规定的系数，以 output_unit / input_unit 表达。"""

    label: str
    input_unit: str
    coefficient: str | Decimal
    source: str
    output_unit: str = "kgce"


@dataclass(frozen=True, slots=True)
class BasicRecipe:
    operation: str
    inputs: tuple[BasicInput, ...]
    output_unit: str
    instructions: str = ""
    scale: str | Decimal = "1"
    energy_factors: tuple[EnergyFactor, ...] = ()
    allow_deductions: bool = False
    calculator: Callable[[list[list[Decimal]]], Decimal] | None = None
    formula: str = ""

    @property
    def repeatable(self):
        return self.operation in {"sum", "sum_products", "band_percent", "weighted_mean", "energy", "special_sum"}


_ENERGY_UNITS = (
    {"kgce": Decimal("1"), "tce": Decimal("1000")},
    {"kJ": Decimal("1"), "MJ": Decimal("1000"), "GJ": Decimal("1000000"), "TJ": Decimal("1000000000")},
    {"kWh": Decimal("1"), "MWh": Decimal("1000"), "kW·h": Decimal("1"), "MW·h": Decimal("1000")},
)
_QUANTITY_UNITS = (
    {"kg": Decimal("1"), "t": Decimal("1000")},
    {"m³": Decimal("1"), "万m³": Decimal("10000")},
    {"Nm³": Decimal("1"), "万Nm³": Decimal("10000")},
) + _ENERGY_UNITS


def energy_units(output_unit):
    """同一量纲内已核定量可选的单位，系数填报采用当前行直接声明的单位。"""
    return next((tuple(family) for family in _ENERGY_UNITS if output_unit in family), (output_unit,))


def equivalent_quantity_units(unit):
    return next((tuple(family) for family in _QUANTITY_UNITS if unit in family), (unit,))


def _convert(amount, unit, output_unit, label, families):
    if unit == output_unit:
        return amount
    for family in families:
        if unit in family and output_unit in family:
            return amount * (family[unit] / family[output_unit])
    raise ValueError(f"{label}的单位 {unit} 无法换算为 {output_unit}。")


def is_blank(raw):
    return raw is None or isinstance(raw, str) and not raw.strip()


def _amount(raw, label, *, minimum=None, maximum=None, allow_zero=True):
    if is_blank(raw):
        raise ValueError(f"请填写{label}。")
    number = parse_decimal(raw, field_name=label)
    if not allow_zero and number == 0:
        raise ValueError(f"{label}不能为 0。")
    if minimum is not None and number < parse_decimal(minimum, field_name=label):
        raise ValueError(f"{label}不能小于 {minimum}。")
    if maximum is not None and number > parse_decimal(maximum, field_name=label):
        raise ValueError(f"{label}不能大于 {maximum}。")
    return number


def _scaled(number, scale):
    factor = parse_decimal(scale, field_name="倍率")
    return number if factor == 1 else number * factor


def _total(values):
    values = iter(values)
    return sum(values, next(values))


def _ratio(numerator, denominator):
    if denominator == 0:
        raise ValueError("分母不能为 0。")
    return numerator / denominator


def _resolve_input(column, raw, source_value):
    if column.reference is None or column.allow_manual_fallback and not is_blank(raw):
        return raw, False
    return source_value(column.reference) if source_value is not None else None, True


def _numeric_rows(recipe, rows, source_value):
    for index, row in enumerate(rows, 1):
        if not isinstance(row, (list, tuple)) or len(row) != len(recipe.inputs):
            raise ValueError(f"第 {index} 行明细不完整。")
        values = []
        for column, raw in zip(recipe.inputs, row, strict=True):
            title = f"第 {index} 行的{column.label}" if recipe.repeatable else column.label
            raw, linked = _resolve_input(column, raw, source_value)
            if linked:
                title = f"关联参数“{column.label}”"
            elif is_blank(raw) and column.default is not None:
                raw = column.default
            number = _amount(raw, title, minimum=column.minimum, maximum=column.maximum,
                             allow_zero=column.allow_zero)
            if column.choices and all(number != Decimal(key) for key, _ in column.choices):
                raise ValueError(f"请选择{title}的规定值。")
            values.append(_scaled(number, column.scale))
        yield values


def _energy_row(recipe, row, index):
    label = f"第 {index} 行"
    if not isinstance(row, dict):
        raise ValueError(f"{label}能源明细不完整。")
    number = _amount(row.get("quantity"), f"{label}能源量", minimum="0")
    mode, unit = row.get("mode"), row.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError(f"请选择或填写{label}的计量单位。")
    deduct = row.get("deduct", False)
    if not isinstance(deduct, bool) or deduct and not recipe.allow_deductions:
        raise ValueError(f"{label}只能填计入量。")
    contribution = _energy_contribution(recipe, row, label, number, mode, unit)
    return contribution.copy_negate() if deduct else contribution


def _energy_contribution(recipe, row, label, number, mode, unit):
    if mode == "converted":
        return _convert(number, unit, recipe.output_unit, label, _ENERGY_UNITS)
    if mode == "custom":
        coefficient = _amount(row.get("coefficient"), f"{label}折算系数", minimum="0", allow_zero=False)
        basis = row.get("basis_unit") or unit
        numerator = row.get("coefficient_output_unit") or recipe.output_unit
    elif mode == "standard":
        factor = next((item for item in recipe.energy_factors if item.label == row.get("factor")), None)
        if factor is None:
            raise ValueError(f"{label}应选择标准规定的折算系数。")
        coefficient = _amount(factor.coefficient, f"{label}标准折算系数", minimum="0", allow_zero=False)
        basis, numerator = factor.input_unit, factor.output_unit
    else:
        raise ValueError(f"请选择{label}的能源填报方式。")
    normalized = _convert(number, unit, basis, label, _QUANTITY_UNITS)
    return _convert(normalized * coefficient, numerator, recipe.output_unit, label, _ENERGY_UNITS)


def _calculate_numeric(recipe, rows, source_value):
    values = list(_numeric_rows(recipe, rows, source_value))
    match recipe.operation:
        case "sum":
            return _total(value for value, in values)
        case "sum_products":
            return _total(reduce(mul, row) for row in values)
        case "ratio":
            return _ratio(*values[0])
        case "percent":
            return _ratio(*values[0]) * 100
        case "band_percent":
            return _ratio(_total(part for part, _ in values), _total(whole for _, whole in values)) * 100
        case "weighted_mean":
            return _ratio(_total(value * weight for value, weight in values), _total(weight for _, weight in values))
        case "special" | "special_sum":
            if recipe.calculator is not None:
                return parse_decimal(recipe.calculator(values), field_name="基础量计算值")
    raise ValueError("该参数没有可用的基础量计算方式。")


def evaluate_basic_recipe(recipe, rows, *, source_value=None):
    """从无损输入得到参数。关联值由调用方提供，空值须先补充。"""
    if not rows:
        raise ValueError("请填写至少一行基础量。")
    if not recipe.repeatable and len(rows) != 1:
        raise ValueError("此处应填写一组基础量。")
    try:
        with localcontext(PROFILE.decimal_context()):
            if recipe.operation == "energy":
                total = _total(_energy_row(recipe, row, index) for index, row in enumerate(rows, 1))
            else:
                total = _calculate_numeric(recipe, rows, source_value)
            return _scaled(total, recipe.scale)
    except DecimalException as exc:
        raise ValueError("基础量计算超出十进制数值范围，请检查填报数据。") from exc


_FORMULAS = {
    "sum": "各行数值相加",
    "sum_products": "逐行相乘，再相加",
    "ratio": "分子 ÷ 分母",
    "percent": "分子 ÷ 分母 × 100",
    "band_percent": "各行分子之和 ÷ 各行分母之和 × 100",
    "weighted_mean": "各行数值与权重乘积之和 ÷ 各行权重之和",
    "energy": "按系数基准换算实物量，逐行计算并统一单位，再汇总",
}


def describe_basic_rows(recipe, rows, *, source_value=None):
    return evaluate_basic_with_trace(recipe, rows, source_value=source_value)[1]


def evaluate_basic_with_trace(recipe, rows, *, source_value=None):
    """一次计算同时返回基础量和审计说明，同一关联参数在本次调用内只读取一次。"""
    if source_value is not None:
        source_value = cache(source_value)
    result = evaluate_basic_recipe(recipe, rows, source_value=source_value)
    descriptions = []
    for index, row in enumerate(rows, 1):
        if recipe.operation == "energy":
            action = "扣减" if row.get("deduct") else "计入"
            parts = [action, row.get("name", ""), f"{row['quantity']} {row['unit']}"]
            if row["mode"] == "converted":
                parts.append("已核定能源量")
            elif row["mode"] == "standard":
                factor = next(factor for factor in recipe.energy_factors if factor.label == row["factor"])
                parts.extend([factor.label, f"{factor.coefficient} {factor.output_unit}/{factor.input_unit}", factor.source])
            else:
                numerator = row.get("coefficient_output_unit") or recipe.output_unit
                basis = row.get("basis_unit") or row["unit"]
                parts.extend([f"折算系数 {row['coefficient']} {numerator}/{basis}", row.get("source") or "填报系数"])
        else:
            parts = []
            for column, raw in zip(recipe.inputs, row, strict=True):
                raw, linked = _resolve_input(column, raw, source_value)
                if is_blank(raw) and column.default is not None:
                    continue
                value = f"{column.label} {raw} {column.unit}".strip()
                if linked:
                    value += "（引用）"
                if column.choices:
                    title = next(label for key, label in column.choices if Decimal(key) == Decimal(raw))
                    value += f"（{title}）"
                if Decimal(column.scale) != 1:
                    value += f" × {column.scale}"
                parts.append(value)
        prefix = f"第 {index} 行 · " if recipe.repeatable else ""
        descriptions.append(prefix + "，".join(part for part in parts if part))
    formula = recipe.formula or _FORMULAS.get(recipe.operation, "按标准公式计算")
    if recipe.operation == "energy" and recipe.allow_deductions and not recipe.formula:
        formula += "计入量与扣减量"
    if Decimal(recipe.scale) != 1:
        formula += f"，结果乘以 {recipe.scale}"
    descriptions.append(f"{formula}，得 {result} {recipe.output_unit}".strip())
    return result, descriptions
