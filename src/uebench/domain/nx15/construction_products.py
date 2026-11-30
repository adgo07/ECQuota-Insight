"""宁夏第二批建材标准的分项明细及限额修正。"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, DecimalException, Inexact, localcontext

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1

from .reporting_period import date_range, full_month_count


_CERAMIC = "gb-21252-2023"
_GLASS = "gb-21340-2019"
_WOOL = "gb-30183-2013"
_MEMBRANE = "gb-30184-2013"
_MULLITE = "gb-36891-2018"

_CERAMIC_THICKNESS = (
    ("lt15", "厚度＜15 mm", "1.00"),
    ("15to18", "15 mm≤厚度＜18 mm", "1.16"),
    ("18to20", "18 mm≤厚度＜20 mm", "1.30"),
    ("20to25", "20 mm≤厚度＜25 mm", "1.40"),
    ("25to30", "25 mm≤厚度＜30 mm", "1.68"),
    ("ge30", "厚度≥30 mm", "1.95"),
)
_GLASS_THICKNESS = (
    ("lt1_6", "厚度＜1.6 mm（表2未列）", "1.00"),
    ("1_6to1_8", "1.6 mm≤厚度≤1.8 mm", "1.8"),
    ("gt1_8to2_1", "1.8 mm＜厚度≤2.1 mm", "1.4"),
    ("gt2_1to3", "2.1 mm＜厚度≤3 mm", "1.2"),
    ("gt3to4", "3 mm＜厚度≤4 mm", "1.1"),
    ("gt4", "厚度＞4 mm", "1.0"),
)
_GLASS_IRON = (
    ("lt0_45", "含铁量＜0.45%", "1.0"),
    ("0_45to1", "0.45%≤含铁量＜1%", "1.1"),
    ("ge1", "含铁量≥1%", "1.3"),
)
_KILN_FACTORS = (
    ("1.00", "核定为前1/3窑期（1.00）"),
    ("1.05", "核定为中间1/3窑期（1.05）"),
    ("1.12", "核定为后1/3窑期（1.12）"),
)
_FUEL_FACTORS = (
    ("1.00", "燃料油或石油焦（1.00）"),
    ("1.08", "天然气（1.08）"),
    ("1.13", "焦炉煤气（1.13）"),
    ("1.20", "发生炉煤气（热）（1.20）"),
)
_ACIDITY = (
    ("le1_4", "酸度系数≤1.4", "1.20"),
    ("gt1_4to1_6", "1.4＜酸度系数≤1.6", "1.00"),
    ("gt1_6to1_8", "1.6＜酸度系数≤1.8", "0.9"),
    ("gt1_8", "酸度系数＞1.8", "0.8"),
)
_WOOL_PRODUCTS = (
    ("bulk", "岩棉、矿渣棉", "0.95"),
    ("board", "板、毡、缝毡", "1.0"),
    ("strip", "岩棉带、矿渣棉带", "1.1"),
)
_WOOL_OUTPUTS = tuple(
    (f"{product}_{acid}", f"{name}，{band}的产量（t）", Decimal(factor), Decimal(acidity))
    for product, name, factor in _WOOL_PRODUCTS
    for acid, band, acidity in _ACIDITY
)
_MEMBRANE_AREAS = {
    "sbs-app": (
        ("area3", "3.0 mm", "1.00"),
        ("area4", "4.0 mm", "1.33"),
        ("area5", "5.0 mm", "1.67"),
    ),
    "self-adhesive-carrier": (
        ("area2", "2.0 mm", "0.67"),
        ("area3", "3.0 mm", "1.00"),
        ("area4", "4.0 mm", "1.33"),
    ),
    "self-adhesive-no-carrier": (
        ("area1_2", "1.2 mm", "0.80"),
        ("area1_5", "1.5 mm", "1.00"),
        ("area2", "2.0 mm", "1.33"),
    ),
}

_FUEL_HEAT = ("fuel_heat", "煤、油、气实际耗量乘低位热值后的合计热量（kJ）")
_ELECTRICITY = ("electricity", "综合电耗（kW·h）")
_MASS = ("output", "同报告期合格品产量（t）")
_AREA = ("output", "同报告期合格品产量（m²）")
_CRITERIA = ("existing", "admission", "advanced")


def _percentage_fields(bands):
    return [(key, f"{label}的合格品产量占比（%，50%填50，无则填0）") for key, label, _ in bands]


def share_groups(standard_id, row_key):
    """各修正维度采用同线同统计期合格品产量，各档不重不漏。"""
    if standard_id == _CERAMIC and (row_key.startswith("ceramic-tile-") or row_key == "ceramic-board"):
        return {"陶瓷厚度": ("m²", _CERAMIC_THICKNESS)}
    if standard_id == _GLASS and row_key.startswith("auto-flat-"):
        return {"平板玻璃厚度": ("重量箱", _GLASS_THICKNESS),
                "平板玻璃含铁量": ("重量箱", _GLASS_IRON)}
    return {}


def share_condition_keys(standard_id, row_key):
    return {key for _, bands in share_groups(standard_id, row_key).values() for key, _, _ in bands}


@dataclass(frozen=True)
class ShareQuantities:
    quantities: dict[str, Decimal]
    total: Decimal


def share_conditions(standard_id, row_key, conditions, raw, *, detail=None):
    """校验分档产量，并保留原始量供各档的加权修正使用。"""
    if raw is None:
        return conditions, {}
    groups = share_groups(standard_id, row_key)
    if not isinstance(raw, Mapping) or not raw or raw.keys() != groups.keys():
        raise ValueError("分档合格品产量不完整或不适用于本工艺")
    if share_condition_keys(standard_id, row_key) & conditions.keys():
        raise ValueError("请在分档产量和已核定占比中选择一种方式")
    trace = {}
    validated = {}
    try:
        with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
            totals = set()
            for name, (unit, bands) in groups.items():
                group = raw[name]
                if not isinstance(group, Mapping) or group.keys() != {key for key, _, _ in bands}:
                    raise ValueError(f"{name}的分档合格品产量不完整")
                quantities = _parsed(group, [(key, f"{label}的合格品产量") for key, label, _ in bands])
                total = sum(quantities.values())
                if total <= 0:
                    raise ValueError(f"{name}各档合格品总产量必须大于0")
                totals.add(total)
                validated[name] = ShareQuantities(quantities, total)
                trace[f"{name}合格品总产量（{unit}）"] = total
                for key, label, _ in bands:
                    trace[f"{label}的合格品产量（{unit}）"] = group[key]
                    trace[f"{label}的计算占比（%）"] = quantities[key] * 100 / total
            if len(totals) != 1:
                raise ValueError("厚度档与含铁量档的合格品总产量须相同")
            if detail is not None and detail.get("output") not in (None, ""):
                output = parse_decimal(detail["output"], field_name="同期明细合格品产量")
                if output not in totals:
                    raise ValueError("各档合格品总产量须与同期明细合格品产量相同")
    except DecimalException as exc:
        raise ValueError("分档产量超出计算数值范围") from exc
    return {**conditions, "_share_quantities": validated}, trace


def output_from_shares(conditions):
    return next(iter(conditions["_share_quantities"].values())).total


def context_fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == _CERAMIC:
        if row_key.startswith("ceramic-tile-") or row_key == "ceramic-board":
            return _percentage_fields(_CERAMIC_THICKNESS)
        if row_key == "alumina-grinding-ball-90-series":
            return [("alumina", "氧化铝质量分数（%，90%填90）")]
    if standard_id == _GLASS and row_key.startswith("auto-flat-"):
        return [
            ("vehicle_share", "用于制造汽车用玻璃原片的产量占比（%，至少90）"),
            ("capacity_use", "年平均产能利用率（%，85%填85）"),
            ("abnormal_days", "生产规格调整引起的非正常生产时长（d）"),
            *_percentage_fields(_GLASS_THICKNESS),
            *_percentage_fields(_GLASS_IRON),
        ]
    return []


def _parsed(data, input_fields):
    parsed = {}
    for key, label in input_fields:
        value = parse_decimal(data.get(key), field_name=label)
        if value < 0:
            raise ValueError(f"{label}不能为负数")
        parsed[key] = value
    return parsed


def _weighted_percentage(values, bands, label, quantities):
    if label in quantities:
        group = quantities[label]
        return sum(group.quantities[key] * Decimal(factor) for key, _, factor in bands) / group.total
    shares = [values[key] for key, _, _ in bands]
    for share, (_, band, _) in zip(shares, bands, strict=True):
        if share > 100:
            raise ValueError(f"{band}的合格品产量占比不能大于100%")
    with localcontext() as validation:
        # Preserve enough digits for any exact sum of these nonnegative shares to reach 100.
        # An inexact sum must not be accepted merely because it rounded to 100.
        validation.prec = max(validation.prec, 3 + sum(len(share.as_tuple().digits) for share in shares))
        validation.clear_flags()
        complete = sum(shares) == 100 and not validation.flags[Inexact]
    if not complete:
        raise ValueError(f"{label}各档的合格品产量占比之和必须等于100%")
    return sum(values[key] * Decimal(factor) for key, _, factor in bands) / 100


def evaluated_limits(standard_id, row_key, limits, conditions):
    inputs = context_fields(standard_id, row_key)
    if not inputs:
        return list(limits)
    quantities = (conditions or {}).get("_share_quantities", {})
    if quantities:
        quantity_keys = share_condition_keys(standard_id, row_key)
        inputs = [(key, label) for key, label in inputs if key not in quantity_keys]
    values = _parsed(conditions or {}, inputs)

    try:
        with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
            if standard_id == _GLASS:
                if not 90 <= values["vehicle_share"] <= 100:
                    raise ValueError("汽车用平板玻璃专用线的汽车玻璃原片产量占比须为90%至100%")
                use = Decimal("1.1") if values["capacity_use"] <= 85 else Decimal(1)
                downtime = Decimal("1.1") if values["abnormal_days"] >= 20 else Decimal(1)
                factor = (
                    use
                    * _weighted_percentage(values, _GLASS_THICKNESS, "平板玻璃厚度", quantities)
                    * _weighted_percentage(values, _GLASS_IRON, "平板玻璃含铁量", quantities)
                    * downtime
                )
            elif row_key == "alumina-grinding-ball-90-series":
                purity = values["alumina"]
                if not 90 <= purity < 100 or purity != purity.to_integral_value():
                    raise ValueError("表6仅明确90%至99%的整百分点上调口径，其他质量分数暂无法判定")
                factor = Decimal(1) + (purity - 90) * Decimal("0.02")
            else:
                factor = _weighted_percentage(values, _CERAMIC_THICKNESS, "陶瓷厚度", quantities)
            return [None if limit is None else Decimal(limit) * factor for limit in limits]
    except DecimalException as exc:
        raise ValueError("输入超出限额修正数值范围") from exc


def _criterion_product(row_key):
    product, _, criterion = row_key.rpartition("--")
    return product if criterion in _CRITERIA else ""


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == _CERAMIC:
        if row_key.startswith(("ceramic-tile-", "dry-pressed-roof-tile-")) or row_key == "ceramic-board":
            output = _AREA
        elif row_key.startswith("sanitary-ware-") or row_key in {
            "dry-hung-hollow-board", "extruded-roof-tile", "alumina-grinding-ball-90-series",
        }:
            output = _MASS
        else:
            return []
        return [_FUEL_HEAT, ("purchased_heat", "综合外购热力（kJ）"), _ELECTRICITY, output]
    if standard_id == _GLASS:
        if row_key.startswith("tempered-"):
            return [("electricity", "同线同品种同厚度加热和冷却工序电耗（kW·h）"), _AREA]
        if row_key.startswith(("flat-", "auto-flat-", "rolled-solar-")):
            output = _MASS if row_key.startswith("rolled-solar-") else (
                "output", "同窑同报告期合格品产量（重量箱）"
            )
            return [
                ("main_fuel", "熔窑主燃料折标量（kgce，待修正）"),
                ("other_energy", "统计边界内其他能源折标量（kgce）"),
                ("kiln_factor", "按表6核定的窑龄区段"),
                ("fuel_factor", "表7单一主燃料类型（混合用已核定单位能耗）"),
                output,
            ]
        if row_key == "cast-stone":
            return [("fuel", "生产耗用燃料折标量（kgce）"), ("electricity_ce", "生产和辅助用电折标量（kgce）"), _MASS]
    if standard_id == _WOOL:
        product = _criterion_product(row_key)
        if product == "comparable-energy":
            numerator = ("total", "已核定且保留一位小数的综合能耗总量（kgce）")
        elif product == "comparable-coke":
            numerator = ("total", "熔融焦炭耗用折标总量（kgce）")
        else:
            return []
        return [numerator, *((key, label) for key, label, _, _ in _WOOL_OUTPUTS)]
    if standard_id == _MEMBRANE:
        bands = _MEMBRANE_AREAS.get(_criterion_product(row_key))
        if bands:
            return [
                _FUEL_HEAT, _ELECTRICITY,
                *((key, f"{label}规格合格品实际面积（m²，无则填0）") for key, label, _ in bands),
            ]
    if standard_id == _MULLITE:
        if row_key == "fused-mullite":
            return [("electricity", "电熔生产合格莫来石块用电量（kW·h）"), _MASS]
        if row_key == "sintered-mullite":
            return [
                ("natural_gas", "天然气用量（m³）"),
                ("gas_factor", "已核定天然气折标系数（kgce/m³，无实测取1.2143）"),
                ("other_energy", "其他能源折标总量（kgce）"),
                _MASS,
            ]
    return []


def shared_fields(standard_id, group):
    if standard_id == _WOOL and group in _CRITERIA:
        return tuple(key for key, _, _, _ in _WOOL_OUTPUTS)
    return ()


def detail_options(standard_id, row_key, key):
    if standard_id == _GLASS and row_key.startswith(("flat-", "auto-flat-", "rolled-solar-")):
        return list({"kiln_factor": _KILN_FACTORS, "fuel_factor": _FUEL_FACTORS}.get(key, ()))
    return []


def field_rules(standard_id, row_key, key, kind):
    if kind == "context":
        if key == "alumina":
            return {"minimum": Decimal(90), "maximum": Decimal(99), "integral": True}
        if key == "vehicle_share":
            return {"minimum": Decimal(90), "maximum": Decimal(100)}
        if key in {"capacity_use", "abnormal_days"}:
            return {"domain": "nonnegative"}
        return {"domain": "nonnegative", "maximum": Decimal(100)}
    if key == "output":
        return {"domain": "positive"}
    if key == "gas_factor":
        return {"domain": "positive"}
    if key == "total" and standard_id == _WOOL and _criterion_product(row_key) == "comparable-energy":
        return {"domain": "nonnegative", "decimal_places": 1}
    return {"domain": "nonnegative"}


def field_dependencies(standard_id, row_key, key, kind):
    if standard_id == _MULLITE and row_key == "sintered-mullite" and key == "gas_factor" and kind == "detail":
        return [("natural_gas", "gt", "0")]
    return []


def zero_result_warning(standard_id, row_key):
    if standard_id == _GLASS and row_key.startswith("tempered-"):
        return "钢化玻璃的单位产品电耗为0，请核对加热和冷却工序用电量是否漏计。"
    if standard_id == _MULLITE and row_key == "fused-mullite":
        return "电熔莫来石的单位产品电耗为0，请核对电熔生产工序用电量是否漏计。"
    return ""


def period_note(standard_id: str, period: str) -> str:
    if standard_id != _MEMBRANE:
        return ""
    dates = date_range(period)
    if dates and full_month_count(*dates) in {3, 6, 12}:
        return ""
    return (
        "填写的统计期无法确认覆盖完整的季度、半年度或年度。GB 30184—2013 第5.1.2.3条要求按上述周期分别计算，"
        "本次结果仅供试算，不能据此作限定值、准入值或先进值结论。"
    )


def validate_group(standard_id: str, entries: dict) -> None:
    if standard_id != _WOOL:
        return
    for criterion in _CRITERIA:
        energy = entries.get(f"comparable-energy--{criterion}", {}).get("detail")
        coke = entries.get(f"comparable-coke--{criterion}", {}).get("detail")
        if energy is None or coke is None:
            continue
        for key, label, _, _ in _WOOL_OUTPUTS:
            if parse_decimal(energy.get(key), field_name=label) != parse_decimal(coke.get(key), field_name=label):
                raise ValueError("综合能耗和熔融焦耗应使用同报告期、同一酸度和产品分类的产量")


def _divide(total: Decimal, output: Decimal) -> Decimal:
    if output <= 0:
        raise ValueError("合格产品产量或折算产量必须大于0")
    return total / output


def _glass_value(row_key: str, values: dict[str, Decimal]) -> Decimal:
    if row_key.startswith("tempered-"):
        return _divide(values["electricity"], values["output"])
    if row_key == "cast-stone":
        return _divide(values["fuel"] + values["electricity_ce"], values["output"])
    kiln = values["kiln_factor"]
    fuel = values["fuel_factor"]
    if kiln not in {Decimal(value) for value, _ in _KILN_FACTORS}:
        raise ValueError("窑龄系数须按表6核定为1.00、1.05或1.12")
    if fuel not in {Decimal(value) for value, _ in _FUEL_FACTORS}:
        raise ValueError("明细使用表7单一主燃料系数；混合燃料请录入已核定的单位能耗")
    return _divide(values["main_fuel"] / (kiln * fuel) + values["other_energy"], values["output"])


def _wool_value(row_key: str, values: dict[str, Decimal]) -> Decimal:
    energy = _criterion_product(row_key) == "comparable-energy"
    total = values["total"]
    digits = total.as_tuple()
    if energy and digits.exponent < -1 and any(digits.digits[digits.exponent + 1:]):
        raise ValueError("综合能耗总量须按原文核定并修约至一位小数")
    folded_output = sum(
        values[key] * (product_factor if energy else 1) / acid_factor
        for key, _, product_factor, acid_factor in _WOOL_OUTPUTS
    )
    if folded_output <= 0:
        raise ValueError("按酸度和产品类别分档的产量至少一项须大于0")
    return _divide(total, folded_output)


def calculate(standard_id: str, row_key: str, values: dict[str, str]) -> Decimal:
    input_fields = fields(standard_id, row_key)
    if not input_fields:
        raise ValueError("所选标准或产品没有明细核算")
    if row_key == "sintered-mullite" and values.get("gas_factor") in (None, ""):
        parsed = _parsed(values, [(key, label) for key, label in input_fields if key != "gas_factor"])
        if parsed["natural_gas"]:
            raise ValueError("有天然气耗量时须录入大于0的天然气折标系数")
        values = parsed
    else:
        values = _parsed(values, input_fields)

    try:
        with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
            if standard_id == _CERAMIC:
                total = (
                    values["fuel_heat"] / Decimal("29307.6")
                    + Decimal("0.00003412") * values["purchased_heat"]
                    + Decimal("0.1229") * values["electricity"]
                )
                return _divide(total, values["output"])
            if standard_id == _GLASS:
                return _glass_value(row_key, values)
            if standard_id == _WOOL:
                return _wool_value(row_key, values)
            if standard_id == _MEMBRANE:
                total = values["fuel_heat"] / Decimal(29308) + Decimal("0.1229") * values["electricity"]
                output = sum(
                    values[key] * Decimal(factor)
                    for key, _, factor in _MEMBRANE_AREAS[_criterion_product(row_key)]
                )
                if output <= 0:
                    raise ValueError("各厚度规格的合格品实际面积至少一项须大于0")
                return _divide(total, output / 1000)
            if row_key == "sintered-mullite":
                if values["natural_gas"] and not values.get("gas_factor"):
                    raise ValueError("有天然气耗量时须录入大于0的天然气折标系数")
                total = values["other_energy"]
                if values["natural_gas"]:
                    total += values["natural_gas"] * values["gas_factor"]
                return _divide(total, values["output"])
            return _divide(values["electricity"], values["output"])
    except DecimalException as exc:
        raise ValueError("输入超出明细核算数值范围") from exc
