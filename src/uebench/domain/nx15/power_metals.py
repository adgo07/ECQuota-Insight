"""候选工业试算中的粗钢、发电、铁矿及铜加工标准。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, DecimalException, localcontext
from functools import partial
from math import prod

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE
from . import scale_detail_quantity

STEEL = "gb-21256-2025"
COAL_POWER = "gb-21258-2024"
GAS_POWER = "gb-45247-2025"
IRON_ORE = "gb-31335-2024"
COPPER = "gb-21350-2023"

_POWER_EXP_PROFILE = replace(
    PROFILE,
    numeric_profile_id="ECQUOTA_POWER_DECIMAL_EXP_V1",
    transcendental_policy="decimal-exp-v1: Python Decimal.exp, correctly rounded, ROUND_HALF_EVEN, precision 28",
)

_STEEL_OUTPUT = {
    "sintering": "合格烧结矿", "pellets": "合格球团矿", "blast": "合格生铁",
    "converter": "转炉合格粗钢", "arc-small": "电弧炉合格粗钢",
    "arc-mid": "电弧炉合格粗钢", "arc-large": "电弧炉合格粗钢",
}
_IRON_OUTPUT = {
    "surface": "采出矿岩量（t）", "underground": "采出原矿量（t）",
    "beneficiation": "选矿处理原矿量（t）", "roasting": "焙烧选别处理原矿量（t）",
}
_BALANCE = (("gross", "统计范围内消耗能源折标量（kgce）"),
            ("recovered", "应扣除的回收能源折标量（kgce）"))
def is_condensing_power(row_key: str) -> bool:
    return row_key.endswith(".condensing.power")


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == STEEL and row_key in _STEEL_OUTPUT:
        return [*_BALANCE, ("output", _STEEL_OUTPUT[row_key] + "产量（t）")]
    if standard_id in (COAL_POWER, GAS_POWER):
        output = "同统计期净供电量（kW·h）" if row_key.endswith(".power") else "同统计期有效供热量（GJ）"
        fuel = ("本纯凝机组供电统计边界内的折标能耗（kgce）" if is_condensing_power(row_key)
                else "已核定的本指标供电或供热分摊折标能耗（kgce）")
        return [("allocated_coal", fuel), ("output", output)]
    if standard_id == IRON_ORE:
        kind = row_key.split("-", 1)[0]
        result = [*_BALANCE, ("output", _IRON_OUTPUT[kind])]
        if kind == "roasting":
            result = [("gross", "选别段消耗能源折标量（kgce）"),
                      ("recovered", "选别段应扣除回收能源折标量（kgce）"), result[-1],
                      ("roast", "焙烧段消耗能源折标量（kgce）"),
                      ("roast_recovery", "焙烧段应扣除回收能源折标量（kgce）")]
        return [*result, *_IRON_DETAIL[kind]]
    if standard_id == COPPER:
        return [("gross", "生产系统能源（含耗能工质）折标量（kgce）"),
                ("auxiliary", "辅助生产系统分摊能耗（kgce）"),
                ("subsidiary", "附属生产系统分摊能耗（kgce）"),
                ("recovered", "应扣除的回收外供等二次能源折标量（kgce）"),
                ("output", "合格产品实物产量（t）")]
    return []


def _input(values, key, label, *, minimum=None, maximum=None):
    value = parse_decimal(values.get(key, ""), field_name=label)
    if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise ValueError(f"{label}超出有效范围")
    return value


def _code(values, key, label, allowed):
    code = str(values.get(key, "")).strip()
    if code not in allowed:
        raise ValueError(f"请选择{label}（{'、'.join(sorted(allowed))}）")
    return code


def _divide(numerator, denominator):
    if denominator <= 0:
        raise ValueError("计算分母必须大于零")
    return numerator / denominator


def _positive(value, label):
    if value <= 0:
        raise ValueError(f"{label}必须大于零")
    return value


def _apply_addition(limits, addition, multiplier=Decimal(1)):
    adjusted = [limit * multiplier + addition if limit is not None else None for limit in limits]
    return adjusted


_STEEL_BLEND = (
    ("rare_earth", "稀土矿用量比例（%）"),
    ("vanadium_titanium", "钒钛磁铁矿用量比例（%）"),
    ("laterite_nickel", "红土镍矿用量比例（%）"),
)
_STEEL_CONTEXT = {
    "sintering": _STEEL_BLEND,
    "pellets": _STEEL_BLEND,
    "blast": (*_STEEL_BLEND, ("ore_grade", "高炉入炉原料品位（%）")),
    "converter": (("scrap", "转炉废钢比（%）"),
                  ("steel_type", "主要钢种（0普碳，1优质碳素结构，2优质轴承等，3深冲等）")),
}
_ARC_CONTEXT = (("furnace_tonnes", "电弧炉容量（t）"), ("hot_metal", "入炉铁水比（%）"),
                ("steel_type", "主要钢种（0普碳，1全不锈钢，2优质碳素结构，3优质轴承等）"))


def _steel_limits(row_key, limits, conditions):
    if row_key in ("sintering", "pellets", "blast"):
        blend = [_input(conditions, key, label, minimum=0, maximum=100) for key, label in _STEEL_BLEND]
        if sum(blend) > 100:
            raise ValueError("各类原料用量比例合计不得超过100%")
        steps = ("0.3", "0.45", "0.5") if row_key == "blast" else ("0.15", "0.2", "1.2")
        addition = sum(value * Decimal(step) for value, step in zip(blend, steps, strict=True))
        if row_key == "blast":
            ore_grade = _input(conditions, "ore_grade", "高炉入炉原料品位", minimum=0, maximum=100)
            _positive(ore_grade, "高炉入炉原料品位")
            addition += min(5, max(0, 62 - ore_grade)) * Decimal("3.61")
        return _apply_addition(limits, addition)
    if row_key == "converter":
        if _input(conditions, "scrap", "转炉废钢比", minimum=0, maximum=100):
            raise ValueError("转炉废钢比修正涉及原文疑义，当前无法确认该工况的有效限额")
        kind = _code(conditions, "steel_type", "转炉主要钢种", {"0", "1", "2", "3"})
        return _apply_addition(limits, Decimal({"0":"0", "1":"0.8", "2":"1.2", "3":"1.5"}[kind]))
    tonnes = _positive(_input(conditions, "furnace_tonnes", "电弧炉容量"), "电弧炉容量")
    match = "arc-small" if tonnes < 50 else "arc-mid" if tonnes < 70 else "arc-large"
    if match != row_key:
        raise ValueError("电弧炉容量与所选限额档不符")
    hot_metal = _input(conditions, "hot_metal", "入炉铁水比", minimum=0, maximum=100)
    kind = _code(conditions, "steel_type", "电弧炉主要钢种", {"0", "1", "2", "3"})
    addition = Decimal({"0":"0", "1":"0", "2":"8", "3":"15"}[kind]) - hot_metal * Decimal("0.8")
    return _apply_addition(limits, addition, Decimal("1.1") if kind == "1" else Decimal(1))


_CAPACITY = ("capacity", "机组容量（MW）")
_GAS_CLASS = (
    ("inlet_temp", "燃气轮机透平第1级静叶入口温度（℃）"),
    ("iso_capacity", "整套机组ISO工况装机容量（MW）"),
    ("turbines", "整套机组燃气轮机台数"),
)
_FUEL_COAL = (
    ("volatility", "干燥无灰基挥发分（%）"),
    ("ash", "收到基灰分（%）"),
    ("sulfur", "收到基硫分（%）"),
    ("moisture", "收到基全水分（%）"),
    ("lhv", "收到基低位发热量（kJ/kg）"),
)
_COAL_DESIGN = (
    ("boiler", "锅炉类型（0常规，1 W火焰，2循环流化床）"),
    ("air", "是否空气冷却（0否，1是）"),
)
_COAL_COOLING = (
    ("cooling", "冷却方式（1直流，2循环，3间接空冷，4直接空冷）"),
    ("lift", "直流冷却水提升高度（m，仅直流冷却时填）"),
)
_COAL_OPERATING = (*_COAL_DESIGN[:1], *_COAL_COOLING,
                   ("coldest", "最冷月份平均气温（℃）"),
                   ("load", "统计期平均负荷（%）"),
                   ("altitude", "海拔（m）"))
_GAS_OPERATING = (
    ("moderate_power", "日均温10℃＜T＜22℃的发电量（MW·h）"),
    ("warm_power", "日均温≥22℃发电量（MW·h）"),
    ("cold_power", "日均温≤10℃发电量（MW·h）"),
    ("carbon_hydrogen", "燃料碳氢质量比"),
    ("lhv", "燃料平均低位发热量（kJ/kg）"),
    ("load", "整套机组统计期平均负荷（%）"),
    ("starts", "统计期内燃气轮机启动次数"),
    ("nameplate", "机组铭牌容量（MW）"),
    ("cooling", "冷却方式（1直流，2机械通风塔，3自然通风塔，4空冷）"),
    ("lift", "直流冷却水泵至凝汽器垂直距离（m，仅直流冷却时填）"),
    ("pump", "直流冷却循环水泵耗电量（MW·h，直流冷却且提升高度大于10 m时填）"),
    ("tower", "机械通风塔耗电量（MW·h，仅机械通风塔冷却时填）"),
    ("boost", "天然气增压系统耗电量（MW·h，无时填0）"),
)
_HEAT_POINTS = (
    ("heat_ratio", "统计期平均供热比（%）"),
    ("outgoing", "统计期机组净供电量"),
    ("extractions", "抽汽点数据（绝压MPa:热量GJ，多点以英文分号隔开）"),
)
_COAL_CLASS = {
    "usc-1000": (1000, None), "usc-600": (600, 1000),
    "sc-600": (600, None), "sc-300": (300, 600),
    "sub-600": (600, None), "sub-300": (300, 600), "hp": (0, None),
}
_GAS_BANDS = {
    "h-500": ("h", 500, None), "f-400": ("f", 400, None), "f-300": ("f", 300, 400),
    "f-100": ("f", 100, 300), "e-100": ("e", 100, None),
}


def _power_context(standard_id, row_key):
    scene, band, service, metric = row_key.split(".")
    if standard_id == COAL_POWER:
        result = [_CAPACITY]
        if scene == "design" and metric == "power":
            result.extend(_COAL_DESIGN)
            if not band.startswith("usc-"):
                result.append(("large_grid", "属于大电网覆盖范围（0否，1是）"))
        elif scene == "existing":
            result.extend(_FUEL_COAL)
            if metric == "power":
                result.extend(_COAL_OPERATING)
    else:
        result = list(_GAS_CLASS)
        if scene == "design" and metric == "power":
            result.append(("air", "是否采用空气冷却（0否，1是）"))
        elif scene == "existing" and metric == "power":
            result.extend(_GAS_OPERATING)
    if scene == "existing" and service == "heating" and metric == "power":
        outgoing_label = "统计期净供电量（MW·h）" if standard_id == GAS_POWER else "统计期净供电量（kW·h）"
        result.extend((_HEAT_POINTS[0], ("outgoing", outgoing_label), _HEAT_POINTS[2]))
    return result


def _in_band(capacity, low, high):
    return capacity >= low and (high is None or capacity < high)


def _check_power_class(standard_id, band, conditions):
    if standard_id == COAL_POWER:
        capacity = _positive(_input(conditions, "capacity", "机组容量"), "机组容量")
        valid = _in_band(capacity, *_COAL_CLASS[band])
    else:
        temperature = _input(conditions, "inlet_temp", "透平初温")
        capacity = _input(conditions, "iso_capacity", "整套机组ISO工况装机容量", minimum=0)
        turbines = _input(conditions, "turbines", "燃气轮机台数", minimum=1)
        if turbines != turbines.to_integral_value():
            raise ValueError("燃气轮机台数必须是整数")
        gas_class = "h" if temperature >= 1500 else "f" if temperature >= 1250 else "e" if temperature >= 1100 else ""
        expected_class, low, high = _GAS_BANDS[band]
        # 比较整套容量与各档整套容量边界，避免相除将临界值舍入到边界。
        valid = (expected_class == gas_class and not turbines.fma(-low, capacity).is_signed()
                 and (high is None or turbines.fma(-high, capacity).is_signed()))
    if not valid:
        fields = "机组容量" if standard_id == COAL_POWER else "透平初温、整套ISO容量和燃气轮机台数"
        raise ValueError(f"{fields}与所选容量或类型档不符，须核实适用档次")


def _exp_minus(value, numerator, divisor):
    """按标准指数先计算无量纲自变量，再执行子配置的参考程序。"""
    with localcontext(_POWER_EXP_PROFILE.decimal_context()) as context:
        return 1 - context.exp(-value * Decimal(numerator) / Decimal(divisor))


def _extraction_efficiency(pressure, air):
    if air:
        if pressure < 3:
            return (Decimal("0.00364") + Decimal("0.202") * _exp_minus(pressure, "1", "1.655")
                    + Decimal("0.154") * _exp_minus(pressure, "1", "0.124"))
        return (Decimal("0.00627") + Decimal("0.166") * _exp_minus(pressure, "1", "6.573")
                + Decimal("0.228") * _exp_minus(pressure, "100", "0.297"))
    if pressure < 3:
        return Decimal("0.176") + Decimal("0.202") * _exp_minus(pressure, "1", "1.190")
    return (Decimal("0.130") + Decimal("0.121") * _exp_minus(pressure, "1", "0.428")
            + Decimal("0.156") * _exp_minus(pressure, "1", "3.221"))


def _extraction_points(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("请填写抽汽点绝压和热量")
    for index, point in enumerate(raw.split(";"), start=1):
        values = point.split(":")
        if len(values) != 2:
            raise ValueError(f"第 {index} 个抽汽点须按“绝压:热量”填写，多点用英文分号隔开")
        pressure_label = f"第 {index} 个抽汽点绝压"
        heat_label = f"第 {index} 个抽汽点热量"
        pressure = _positive(parse_decimal(values[0], field_name=pressure_label), pressure_label)
        if pressure > 9:
            raise ValueError(f"{pressure_label}超过公式9 MPa上限")
        heat = _positive(parse_decimal(values[1], field_name=heat_label), heat_label)
        yield pressure, heat


def _validate_extractions(raw):
    tuple(_extraction_points(raw))


def _validate_heat_ratio(raw):
    value = parse_decimal(raw, field_name="统计期平均供热比")
    if not 0 < value < 100:
        raise ValueError("必须大于0且小于100%")


def _heating_factor(standard_id, conditions, *, air):
    alpha = _input(conditions, "heat_ratio", "供热比", minimum=0, maximum=100) / 100
    if not 0 < alpha < 1:
        raise ValueError("供热供电时供热比必须大于0且小于100%")
    outgoing = _positive(_input(conditions, "outgoing", "净供电量"), "净供电量")
    heat_to_power = 0
    unit_factor = 10**6 if standard_id == COAL_POWER else 10**3
    for pressure, heat in _extraction_points(conditions.get("extractions", "")):
        heat_to_power += _extraction_efficiency(pressure, air) * (heat * unit_factor / (3600 * outgoing))
    return (1 - alpha) * (1 + heat_to_power)


def _coal_fuel_factor(conditions):
    volatility, ash, sulfur, moisture, lhv = (
        _input(conditions, key, label, minimum=0, maximum=100 if key != "lhv" else None)
        for key, label in _FUEL_COAL
    )
    _positive(lhv, "收到基低位发热量")
    volatility_factor = 1 + Decimal("7.138" if volatility < 10 else "3.569") * ash / lhv if volatility <= 19 else 1
    ash_factor = 1 + Decimal("0.001") * max(0, ash - 30)
    sulfur_factor = 1 + Decimal("0.004") * max(0, sulfur - 1)
    moisture_factor = Decimal("1.010") + Decimal("2.300") * (moisture - 20) / lhv if moisture > 20 else 1
    return volatility_factor * ash_factor * sulfur_factor * moisture_factor


def _coal_design_increase(conditions, band):
    if not band.startswith("usc-") and _code(conditions, "large_grid", "大电网覆盖条件", {"0", "1"}) != "1":
        raise ValueError("表1该档供电2级仅适用于大电网覆盖范围，当前暂不能判定")
    boiler = _code(conditions, "boiler", "锅炉类型", {"0", "1", "2"})
    air = _code(conditions, "air", "是否空气冷却", {"0", "1"}) == "1"
    if boiler == "1" and air:
        raise ValueError("W火焰炉同时空冷的设计增加值缺少明确叠加规则")
    return Decimal({("0", False):0, ("0", True):15, ("1", False):9, ("2", False):15, ("2",True):25}[(boiler, air)])


def _coal_power_factors(conditions, *, heating):
    boiler = _code(conditions, "boiler", "锅炉类型", {"0", "1", "2"})
    addition = Decimal({"0":0, "1":3, "2":15}[boiler])
    cooling = _code(conditions, "cooling", "冷却方式", {"1", "2", "3", "4"})
    if cooling == "1":
        lift = _input(conditions, "lift", "冷却水提升高度", minimum=0)
        cooling_factor = 1 + Decimal("0.009") * (lift - 10) / lift if lift > 10 else 1
    else:
        cooling_factor = Decimal({"2":"1.010", "3":"1.040", "4":"1.050"}[cooling])
    temperature = _input(conditions, "coldest", "最冷月份平均气温")
    temperature_factor = 1 + Decimal("0.002") * min(5, max(0, temperature + 5))
    load = _input(conditions, "load", "平均机组负荷", minimum=0, maximum=100)
    load_factor = Decimal("7.254") - Decimal("0.633") * _exp_minus(load, "1", "29.822") - Decimal("5.643") * _exp_minus(load, "1", "6.871")
    altitude = _input(conditions, "altitude", "海拔")
    altitude_factor = Decimal("1.015") if altitude >= 2000 else 1
    heat = _heating_factor(COAL_POWER, conditions, air=cooling in {"3", "4"}) if heating else 1
    total = prod((_coal_fuel_factor(conditions), cooling_factor, temperature_factor, load_factor, altitude_factor, heat))
    return addition, total


def _interpolate(x, points):
    for index in range(1, len(points)-1):
        if x <= points[index][0]:
            break
    else:
        index = len(points) - 1
    x0, y0 = points[index - 1]
    x1, y1 = points[index]
    if x == x0:
        return y0
    if x == x1:
        return y1
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def _gas_power_factor(conditions, *, high_capacity, heating):
    power = [_input(conditions, key, label, minimum=0) for key, label in _GAS_OPERATING[:3]]
    total_power = _positive(sum(power), "总发电量")
    temperature = sum(amount / total_power * Decimal(coefficient) for amount, coefficient in
                      zip(power, ("1", "1.014", "1.008") if high_capacity else ("1", "1.022", "1.004"), strict=True))
    ratio = _input(conditions, "carbon_hydrogen", "燃料碳氢质量比")
    lhv = _positive(_input(conditions, "lhv", "燃料平均低位发热量"), "燃料平均低位发热量")
    formulas = (("3.00","1.336","0.994"), ("3.15","1.394","0.994"), ("3.30","1.782","0.992")) if high_capacity else (
        ("3.00","2.516","0.988"), ("3.15","0.743","0.997"), ("3.27","2.606","0.989")
    )
    points = [(Decimal(x), Decimal(a) * lhv * Decimal("0.0000001") + Decimal(b)) for x, a, b in formulas]
    if not points[0][0] <= ratio <= points[-1][0]:
        raise ValueError("燃料碳氢质量比超出表3的可插值范围")
    fuel = _interpolate(ratio, points)
    load = _input(conditions, "load", "统计期平均负荷", minimum=0, maximum=100) / 100
    load_factor = Decimal("1.538") - Decimal("0.592") * _exp_minus(load, "1", "0.411")
    starts = _input(conditions, "starts", "燃气轮机启动次数", minimum=0)
    if starts != starts.to_integral_value():
        raise ValueError("启动次数必须为整数")
    nameplate = _positive(_input(conditions, "nameplate", "机组铭牌容量"), "机组铭牌容量")
    start_factor = 1 + Decimal("0.114" if high_capacity else "0.124") * (starts * nameplate / total_power)
    cooling = _code(conditions, "cooling", "冷却方式", {"1", "2", "3", "4"})
    if cooling == "1":
        lift = _input(conditions, "lift", "直流冷却水提升高度", minimum=0)
        cooling_factor = 1
        if lift > 10:
            pump = _input(conditions, "pump", "循环水泵耗电量", minimum=0, maximum=total_power)
            cooling_factor += (lift - 10) * pump / (lift * total_power)
    elif cooling == "2":
        tower = _input(conditions, "tower", "机械通风塔耗电量", minimum=0, maximum=total_power)
        cooling_factor = 1 + tower / total_power
    else:
        cooling_factor = Decimal("1.002" if cooling == "3" else "1.025")
    boost = 1 + _input(conditions, "boost", "增压耗电量", minimum=0, maximum=total_power) / total_power
    heat = _heating_factor(GAS_POWER, conditions, air=cooling == "4") if heating else 1
    return prod((temperature, fuel, load_factor, start_factor, cooling_factor, boost, heat))


def _power_limits(standard_id, row_key, limits, conditions):
    scene, band, service, metric = row_key.split(".")
    _check_power_class(standard_id, band, conditions)
    if standard_id == COAL_POWER:
        if scene == "design":
            if metric == "heat":
                return limits
            return _apply_addition(limits, _coal_design_increase(conditions, band))
        if metric == "heat":
            return [limits[0], limits[1], limits[2] * _coal_fuel_factor(conditions)]
        addition, factor = _coal_power_factors(conditions, heating=service=="heating")
        return [(limit + addition) * factor if limit is not None else None for limit in limits]
    if metric == "heat":
        return limits
    if scene == "design":
        air = _code(conditions, "air", "是否空气冷却", {"0", "1"}) == "1"
        return _apply_addition(limits, Decimal(5) if air else Decimal(0))
    high_capacity = _GAS_BANDS[band][1] >= 300
    factor = _gas_power_factor(conditions, high_capacity=high_capacity, heating=service=="heating")
    return _apply_addition(limits, Decimal(0), factor)

_TRANSPORT = tuple(tuple(map(Decimal, series.split())) for series in ("3 4 5 6", "4 5.5 7 8.5", "5 8 11 14"))
_SURFACE_DRAIN = (
    ("0", ".05", ".10"), (".03", ".08", ".13"), (".05", ".10", ".16"), (".08", ".13", ".18"),
)
_UNDERGROUND_DRAIN = (
    ("0", ".11", ".23"), (".08", ".20", ".32"), (".15", ".28", ".41"), (".23", ".36", ".50"),
    (".31", ".44", ".59"), (".39", ".52", ".68"), (".47", ".60", ".77"), (".55", ".68", ".86"),
)
_MONTHS = (0, 3, 4, 5, 6)

_DRAIN_AND_ALTITUDE = (
    ("drain_amount", "年排水量（万t）"),
    ("drain_height", "排水高度（m，年排水量为0时可空）"),
    ("altitude", "矿山海拔（m）"),
)
_IRON_DETAIL = {
    "surface": (
        ("transport", "运输（1汽车，2汽车-铁路，3汽车-胶带）"),
        ("distance", "平均运距（km）"),
        ("heating_months", "取暖期（月）"),
        *_DRAIN_AND_ALTITUDE,
    ),
    "underground": (
        ("lift", "提升高度（m）"), ("ventilation", "风路长度（m）"),
        ("preheated", "井口预热（0否，1是）"), ("heating_months", "取暖期（月）"),
        *_DRAIN_AND_ALTITUDE,
    ),
    "beneficiation": (
        ("milling", "磨矿（1一段，2二段，3三段，4自磨加一段，5自磨加二段）"),
        ("flotation_heat", "浮选是否加温（0否，1是）"),
        ("mean_temperature", "年平均气温（℃，浮选加温时填）"),
        ("heating_months", "取暖期（月）"), ("altitude", "矿山海拔（m）"),
    ),
}
_IRON_DETAIL["roasting"] = _IRON_DETAIL["beneficiation"]


def _lookup(x, axes, values):
    points = [(Decimal(axis), Decimal(value)) for axis, value in zip(axes, values, strict=True)]
    return _interpolate(x, points)


def _drain_factor(values, surface):
    amount = _input(values, "drain_amount", "年排水量", minimum=0)
    if amount == 0:
        return Decimal(0)
    height = _input(values, "drain_height", "排水高度", minimum=0)
    heights = (100, 200, 300) if surface else (400, 700, 1000)
    matrix = _SURFACE_DRAIN if surface else _UNDERGROUND_DRAIN
    amounts = range(200, 200+100*len(matrix), 100)
    values_at_height = [_lookup(height, heights, row) for row in matrix]
    return _lookup(amount, amounts, values_at_height)


def _iron_factor(kind, values):
    months = _input(values, "heating_months", "取暖期", minimum=0, maximum=12)
    altitude = _input(values, "altitude", "矿山海拔")
    upper_altitude = 5000 if kind in ("beneficiation", "roasting") else 4500
    plateau = _lookup(max(2000, altitude), (2000, 3000, 4000, upper_altitude), ("1", "1.05", "1.15", "1.25"))
    if kind == "surface":
        transport = _code(values, "transport", "运输方式", {"1", "2", "3"})
        distance = _input(values, "distance", "平均运距", minimum=0)
        axes = _TRANSPORT[int(transport)-1]
        transport_factor = _lookup(max(distance, axes[0]), axes, ("0", ".18", ".37", ".55"))
        heating = _lookup(months, _MONTHS, ("0", ".08", ".11", ".14", ".18"))
        return (1 + transport_factor + _drain_factor(values, True) + heating) * plateau
    if kind == "underground":
        lift = _input(values, "lift", "提升高度", minimum=0)
        lift_factor = _lookup(lift, (300, 500, 800, 1000, 1600), ("-.12", "0", ".18", ".30", ".66"))
        ventilation = _input(values, "ventilation", "风路长度", minimum=0)
        ventilation_factor = _lookup(ventilation, (2000, 2500, 3000, 4000, 5000), ("-.04", "0", ".04", ".13", ".22"))
        preheated = _code(values, "preheated", "井口预热", {"0", "1"}) == "1"
        coefficients = ("0", ".25", ".34", ".43", ".54") if preheated else ("0", ".09", ".12", ".15", ".19")
        heating = _lookup(months, _MONTHS, coefficients)
        return (1 + lift_factor + _drain_factor(values, False) + ventilation_factor + heating) * plateau
    milling = _code(values, "milling", "磨矿方式", {"1", "2", "3", "4", "5"})
    milling_factor = Decimal(("-.15", "0", ".10", ".12", ".15")[int(milling)-1])
    flotation = Decimal(0)
    if _code(values, "flotation_heat", "浮选加温", {"0", "1"}) == "1":
        temperature = _input(values, "mean_temperature", "年平均气温")
        flotation = _lookup(temperature, (0, 5, 10, 15, 20, 25), (".55", ".45", ".35", ".25", ".15", "0"))
    heating = _lookup(months, _MONTHS, ("0", ".2", ".3", ".4", ".5"))
    return (1 + milling_factor + flotation + heating) * plateau


_COPPER_DIAMETER = {"extruded-bar", "extruded-wire", "continuous-bar", "continuous-wire"}
_COPPER_FOIL = {"hot-roll", "horizontal-cast", "continuous-extrusion"}
_COPPER_SIZE = ("diameter", "产品直径（mm）")
_COPPER_FOIL_FIELDS = (("foil", "是否箔材（0否，1是）"), ("thickness", "箔材厚度（mm，仅箔材填写）"))


def _copper_context(row_key):
    route, material, stage = row_key.split(".") if not row_key.startswith("electric.") else ("electric", "", "")
    if stage not in ("process", "full"):
        return []
    if route == "tube":
        result = [("diameter", "管材外径（mm）"), ("finned", "翅片管材（0否，1是）")]
        if material == "copper":
            result.append(("extruded", "挤压工艺（0否，1是）"))
        return result
    if route in _COPPER_DIAMETER:
        return [_COPPER_SIZE]
    if route in _COPPER_FOIL:
        return list(_COPPER_FOIL_FIELDS)
    return []


def _copper_multiplier(row_key, conditions):
    route, material, stage = row_key.split(".") if not row_key.startswith("electric.") else ("electric", "", "")
    if stage not in ("process", "full"):
        return Decimal(1)
    if route == "tube":
        diameter = _positive(_input(conditions, "diameter", "管材外径"), "管材外径")
        finned = _code(conditions, "finned", "翅片管材", {"0", "1"}) == "1"
        extruded = material == "copper" and _code(conditions, "extruded", "挤压工艺", {"0", "1"}) == "1"
        factors = [factor for active, factor in ((finned, "1.1"), (diameter <= 4, "1.2"), (extruded, "1.1")) if active]
        if len(factors) > 1:
            raise ValueError("同时符合多个表2规格修正脚注，当前暂不能判定")
        return Decimal(factors[0]) if factors else Decimal(1)
    if route in _COPPER_DIAMETER:
        diameter = _positive(_input(conditions, "diameter", "产品直径"), "产品直径")
        for low, high, factor in (("0.2","0.8","2.4"), ("0.8","1.5","1.8"), ("1.5","3.0","1.35")):
            if Decimal(low) < diameter <= Decimal(high):
                return Decimal(factor)
    if route in _COPPER_FOIL and _code(conditions, "foil", "箔材", {"0", "1"}) == "1":
        thickness = _positive(_input(conditions, "thickness", "箔材厚度"), "箔材厚度")
        if route == "continuous-extrusion" and thickness < Decimal("0.15"):
            return Decimal("1.2")
        if route != "continuous-extrusion" and Decimal("0.06") <= thickness <= Decimal("0.15"):
            return Decimal("1.2")
    return Decimal(1)


def context_fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == STEEL:
        return list(_ARC_CONTEXT if row_key.startswith("arc-") else _STEEL_CONTEXT.get(row_key, ()))
    if standard_id in (COAL_POWER, GAS_POWER):
        return _power_context(standard_id, row_key)
    if standard_id == COPPER:
        return _copper_context(row_key)
    return []


def _validate_capacity(raw, low, high, label):
    value = _positive(parse_decimal(raw, field_name=label), label)
    if not _in_band(value, low, high):
        detail = f"至少为 {low}" if high is None else f"须在 [{low}, {high}) 内"
        raise ValueError(f"按所选档，{label}{detail}")


def field_rules(standard_id: str, row_key: str, key: str, kind: str) -> dict:
    rules = {"required": True, "domain": "nonnegative"}
    if kind == "detail":
        if key == "output":
            rules["domain"] = "positive"
        if standard_id == IRON_ORE:
            if key in {"altitude", "mean_temperature"}:
                rules["domain"] = None
            if key == "heating_months":
                rules["maximum"] = Decimal(12)
        return rules
    if key in {"ore_grade", "capacity", "furnace_tonnes", "lhv", "nameplate", "outgoing", "diameter", "thickness"}:
        rules["domain"] = "positive"
    if key in {"rare_earth", "vanadium_titanium", "laterite_nickel", "ore_grade", "scrap", "hot_metal",
               "volatility", "ash", "sulfur", "moisture", "load"}:
        rules["maximum"] = Decimal(100)
    if key in {"altitude", "coldest", "inlet_temp"}:
        rules["domain"] = None
    if key in {"starts", "turbines"}:
        rules["integral"] = True
    if key == "turbines":
        rules["minimum"] = Decimal(1)
    if key == "carbon_hydrogen":
        band = row_key.split(".")[1]
        rules.update(minimum=Decimal("3.00"), maximum=Decimal("3.30" if _GAS_BANDS[band][1] >= 300 else "3.27"))
    if key == "capacity" and standard_id == COAL_POWER:
        low, high = _COAL_CLASS[row_key.split(".")[1]]
        rules["validate_text"] = partial(_validate_capacity, low=low, high=high, label="机组容量")
    if key == "furnace_tonnes":
        low, high = {"arc-small": (0, 50), "arc-mid": (50, 70), "arc-large": (70, None)}[row_key]
        rules["validate_text"] = partial(_validate_capacity, low=low, high=high, label="电弧炉容量")
    if key == "heat_ratio":
        rules["validate_text"] = _validate_heat_ratio
    if key == "extractions":
        rules["validate_text"] = _validate_extractions
    return rules


def field_dependencies(standard_id: str, row_key: str, key: str, kind: str) -> tuple:
    if kind == "detail" and standard_id == IRON_ORE:
        if key == "drain_height":
            return (("drain_amount", "gt", "0"),)
        if key == "mean_temperature":
            return (("flotation_heat", "eq", "1"),)
    if kind == "context" and standard_id in (COAL_POWER, GAS_POWER):
        if key == "lift":
            return (("cooling", "eq", "1"),)
        if key == "pump":
            return (("cooling", "eq", "1"), ("lift", "gt", "10"))
        if key == "tower":
            return (("cooling", "eq", "2"),)
    if kind == "context" and standard_id == COPPER and key == "thickness":
        return (("foil", "eq", "1"),)
    return ()


def evaluated_limits(standard_id: str, row_key: str, limits: list[Decimal | None], conditions: dict[str, str]) -> list[Decimal | None]:
    with localcontext(PROFILE.decimal_context()):
        if standard_id == STEEL:
            return _steel_limits(row_key, limits, conditions)
        if standard_id in (COAL_POWER, GAS_POWER):
            return _power_limits(standard_id, row_key, limits, conditions)
        if standard_id == COPPER:
            return _apply_addition(limits, Decimal(0), _copper_multiplier(row_key, conditions))
        return limits


def calculate(standard_id: str, row_key: str, values: dict[str, str]) -> Decimal:
    required = fields(standard_id, row_key)
    if not required or set(values) != {key for key, _ in required}:
        raise ValueError("明细计量项不完整")
    labels = dict(required)
    with localcontext(PROFILE.decimal_context()):
        output = _positive(_input(values, "output", labels["output"]), labels["output"])
        if standard_id in (COAL_POWER, GAS_POWER):
            factor = 1000 if row_key.endswith(".power") else 1
            return _input(values, "allocated_coal", "分摊折标能耗", minimum=0) * factor / output
        gross = _input(values, "gross", "消耗能源折标量", minimum=0)
        recovered = _input(values, "recovered", "回收能源折标量", minimum=0)
        if standard_id == COPPER:
            gross += (_input(values, "auxiliary", "辅助生产系统分摊能耗", minimum=0)
                      + _input(values, "subsidiary", "附属生产系统分摊能耗", minimum=0))
        if recovered > gross and row_key != "converter":
            raise ValueError(f"{labels['recovered']}不能超过统计范围内消耗量")
        raw = (gross - recovered) / output
        if standard_id != IRON_ORE:
            return raw
        kind = row_key.split("-", 1)[0]
        comparable = _divide(raw, _iron_factor(kind, values))
        if kind != "roasting":
            return comparable
        roast = _input(values, "roast", "焙烧段能源消耗量", minimum=0)
        roast_recovery = _input(values, "roast_recovery", "焙烧段回收能源量", minimum=0, maximum=roast)
        return (roast - roast_recovery) / output + comparable


def shared_fields(standard_id: str, group: str) -> tuple[str, ...]:
    return ()


def validate_group(standard_id: str, entries: dict) -> None:
    if standard_id not in (COAL_POWER, GAS_POWER):
        return
    power_key = next((key for key in entries if key.endswith(".heating.power")), None)
    if power_key is None:
        return
    power = entries[power_key].get("conditions") or {}
    # 供热基础量有误时，试算入口会先移除该指标。供电自身的两处净供电量仍须核对。
    power_detail = entries[power_key].get("detail") or {}
    if _known_difference(power_detail.get("output"), power.get("outgoing"), "净供电量",
                         scale=_net_supply_scale(standard_id)):
        raise ValueError("供电明细和供热影响修正使用的同一统计期净供电量必须一致")

    heat_key = power_key.removesuffix(".power") + ".heat"
    if heat_key not in entries:
        return
    heat = entries[heat_key].get("conditions") or {}
    heat_keys = dict(context_fields(standard_id, heat_key))
    for key, label in context_fields(standard_id, power_key):
        if key in heat_keys and _known_difference(power.get(key), heat.get(key), label):
            raise ValueError(f"{label}在同一机组的供电和供热指标必须一致")


def _net_supply_scale(standard_id):
    return Decimal(1000 if standard_id == GAS_POWER else 1)


def _known_difference(left, right, label, *, scale=Decimal(1)):
    if left in (None, "") or right in (None, ""):
        return False
    try:
        with localcontext(PROFILE.decimal_context()):
            left_value = parse_decimal(left, field_name=label)
            right_value = parse_decimal(right, field_name=label)
            return left_value != scale_detail_quantity(right_value, scale)
    except (ValueError, TypeError, DecimalException):
        # 由相应指标记录本身的无效输入或待补资料。
        return False

_YES_NO = [("0", "否"), ("1", "是")]
_BOILER_OPTIONS = [("0", "常规锅炉"), ("1", "W火焰炉"), ("2", "循环流化床锅炉")]
_COAL_COOLING_OPTIONS = [
    ("1", "直流冷却"), ("2", "循环冷却"), ("3", "间接空冷"), ("4", "直接空冷"),
]
_GAS_COOLING_OPTIONS = [
    ("1", "直流冷却"), ("2", "循环冷却（机械通风塔）"), ("3", "循环冷却（自然通风塔）"), ("4", "空气冷却"),
]
_STEEL_KINDS = {
    "converter": [("0", "普碳钢"), ("1", "优质碳素结构钢"), ("2", "优质轴承钢、齿轮钢、硬线钢及工模具钢等"),
                  ("3", "深冲钢、超深冲钢、管线钢等")],
    "arc": [("0", "普碳钢"), ("1", "全不锈钢"), ("2", "优质碳素结构钢"),
            ("3", "优质轴承钢、齿轮钢、硬线钢及工模钢等")],
}


def context_options(standard_id: str, row_key: str, key: str) -> list[tuple[str, str]]:
    if key in {"air", "large_grid", "finned", "extruded", "foil"}:
        return _YES_NO
    if standard_id == STEEL and key == "steel_type":
        return _STEEL_KINDS["converter" if row_key == "converter" else "arc"]
    if standard_id == COAL_POWER and key == "boiler":
        return _BOILER_OPTIONS
    if key == "cooling":
        return _COAL_COOLING_OPTIONS if standard_id == COAL_POWER else _GAS_COOLING_OPTIONS
    return []


def detail_options(standard_id: str, row_key: str, key: str) -> list[tuple[str, str]]:
    if standard_id != IRON_ORE:
        return []
    if key in {"preheated", "flotation_heat"}:
        return _YES_NO
    if key == "transport":
        return [("1", "汽车"), ("2", "汽车-铁路"), ("3", "汽车-胶带")]
    if key == "milling":
        return [("1", "一段磨矿"), ("2", "二段磨矿"), ("3", "三段磨矿"),
                ("4", "自磨加一段磨矿"), ("5", "自磨加二段磨矿")]
    return []


def detail_from_conditions(standard_id: str, row_key: str) -> dict[str, tuple[str, Decimal]]:
    if standard_id in (COAL_POWER, GAS_POWER) and "outgoing" in dict(context_fields(standard_id, row_key)):
        return {"output": ("outgoing", _net_supply_scale(standard_id))}
    return {}
