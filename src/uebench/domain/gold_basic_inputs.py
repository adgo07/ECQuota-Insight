"""GB 32032—2024 附录C、附录D的金矿开采和选冶系数。"""

from decimal import Decimal
from functools import partial

from .basic_parameters import BasicInput, BasicRecipe


_HEATING_MONTHS = ("0", "3", "4", "5", "6")
_HEATING = {
    "mining-open": ("0", ".08", ".10", ".12", ".15"),
    "mining-underground": ("0", ".10", ".13", ".16", ".20"),
    "processing-heap-leach": ("0", ".30", ".42", ".58", ".75"),
    "processing-flotation": ("0", ".20", ".35", ".43", ".55"),
    "processing-ore-cyanide": ("0", ".20", ".35", ".43", ".55"),
    "processing-concentrate-cyanide": ("0", ".10", ".12", ".15", ".20"),
}
_MINE_DEPTH = (
    ("0", "0", "0"), (".10", ".08", ".06"), (".21", ".18", ".15"),
    (".36", ".33", ".30"), (".58", ".54", ".49"), (".90", ".83", ".76"),
    ("1.35", "1.22", "1.12"), ("1.96", "1.74", "1.58"),
)
_PARTICLE = {
    "processing-heap-leach": ("入堆粒度", "mm", (6, 15), (".20", "0"), ".20", "0"),
    "processing-flotation": ("磨矿粒度中小于0.074 mm的含量", "%", (60, 70, 80, 90, 95),
                             ("0", ".08", ".20", ".35", ".45"), "0", None),
    "processing-ore-cyanide": ("磨矿粒度中小于0.074 mm的含量", "%", (80, 90, 99),
                               ("0", ".15", ".25"), "0", None),
    "processing-concentrate-cyanide": ("磨矿粒度中小于0.037 mm的含量", "%", (80, 90, 99),
                                       ("0", ".08", ".20"), "0", None),
}
_TAILINGS = {
    "processing-flotation": ".30", "processing-ore-cyanide": ".30", "processing-concentrate-cyanide": ".18",
    "processing-bio-oxidation": ".04", "processing-pressure-oxidation": ".04",
}
_CYANIDE_TREATMENT = {
    "processing-concentrate-cyanide": ".30", "processing-concentrate-roasting": ".15",
    "processing-bio-oxidation": ".06", "processing-pressure-oxidation": ".06",
}


def _interpolate(value, axes, coefficients, before, beyond, label):
    """各内插档上界均为开端。达到最后端点后，按后续表列档取值或提示核定。"""
    if value < axes[0]:
        return Decimal(before)
    for i, right in enumerate(axes[1:]):
        if value < right:
            left = axes[i]
            base = Decimal(coefficients[i])
            return base + (value - left) * (Decimal(coefficients[i + 1]) - base) / (right - left)
    if beyond is None:
        raise ValueError(f"{label}超出附录表列范围，请先核定适用依据。")
    return Decimal(beyond)


def _choice(label, pairs):
    return BasicInput(label, choices=tuple(pairs))


def _heating_input():
    return _choice("采暖期（月）", ((value, f"{value}个月") for value in _HEATING_MONTHS))


def _heating(row, months):
    return Decimal(_HEATING[row][_HEATING_MONTHS.index(str(int(months)))])


def _open_pit(rows):
    strip, distance, heating = rows[0]
    transport = _interpolate(distance, (1, 2, 3, 5), ("0", ".10", ".20", ".40"), "0", None, "露天运输距离")
    return min(strip, Decimal(10)) + transport + _heating("mining-open", heating)


def _underground(band, rows):
    depth, fill, water, development, heating = rows[0]
    if depth >= 2400:
        raise ValueError("矿井深度超出表C.3范围，请先核定适用依据。")
    depth_coefficient = Decimal(_MINE_DEPTH[int(depth // 300)][band])
    dewater = _interpolate(water, (10, 100, 200, 500), ("0", ".12", ".24", ".60"), "0", ".62", "年涌水量")
    drivage = _interpolate(development, (500, 1000, 3000, 5000, 10000),
                           ("0", ".15", ".35", ".55", "1.05"), "0", None, "采掘比")
    return depth_coefficient + fill + dewater + drivage + _heating("mining-underground", heating)


def _processing(calculate, rows):
    return sum(operation(value) for operation, value in zip(calculate, rows[0], strict=True))


def _processing_recipe(row):
    inputs = []
    operations = []
    if row in _PARTICLE:
        label, unit, axes, coefficients, before, beyond = _PARTICLE[row]
        inputs.append(BasicInput(label, unit, maximum="100" if unit == "%" else None))
        operations.append(partial(_interpolate, axes=axes, coefficients=coefficients,
                                  before=before, beyond=beyond, label=label))
        inputs.append(_heating_input())
        operations.append(partial(_heating, row))
    if row in _TAILINGS:
        inputs.append(_choice("有无适用尾矿金属回收（不含加温浮选、制备水泥和建材）",
                              (("0", "无"), (_TAILINGS[row], "有"))))
        operations.append(Decimal)
    if row == "processing-concentrate-roasting":
        inputs.append(_choice("金精矿焙烧工艺", (("0", "制酸收金"), (".65", "制酸收铜收金"),
                                                    (".75", "制酸收砷收铜收金"))))
        operations.append(Decimal)
    if row == "processing-bio-oxidation":
        inputs.append(BasicInput("生物氧化原料硫质量分数", "%", maximum="100"))
        operations.append(partial(_interpolate, axes=(8, 24, 40), coefficients=("0", ".10", ".30"),
                                  before="0", beyond=None, label="生物氧化原料硫质量分数"))
    if row in _CYANIDE_TREATMENT:
        inputs.append(_choice("氰化尾矿无害化处置", (("0", "不适用或压滤氰渣环保处理"),
                                                  (_CYANIDE_TREATMENT[row], "压滤氰渣和含氰废水环保处理"))))
        operations.append(Decimal)
    if not inputs:
        return None
    return BasicRecipe(
        "special", tuple(inputs), "", "按附录D核对实际工况。超出表列范围时采用已有依据的核定值。",
        calculator=partial(_processing, tuple(operations)), formula="按表D.1至D.6确定适用系数后求和",
    )


def gold_factors(row):
    if row == "mining-open":
        return BasicRecipe(
            "special", (BasicInput("该坑口当年实际生产剥采比", "t/t"),
                        BasicInput("矿石及废石出坑后的平均运距", "km"), _heating_input()), "",
            "按表C.1、C.2和C.7确定露天开采系数。运距表外需先核定。",
            calculator=_open_pit, formula="剥采系数＋运输系数＋采暖系数",
        )
    if row.startswith("mining-underground-"):
        band = {"small": 0, "medium": 1, "large": 2}[row.rsplit("-", 1)[-1]]
        return BasicRecipe(
            "special",
            (BasicInput("矿井开采深度", "m"),
             _choice("充填料浆输送方式", (("0", "不适用"), (".10", "自流输送"), (".15", "泵压输送"))),
             BasicInput("年涌水量", "万m³/a"), BasicInput("采掘比", "m/万t"), _heating_input()), "",
            "矿井生产能力由所选档位确定。矿井深度或采掘比表外需先核定。",
            calculator=partial(_underground, band), formula="矿井深度系数＋充填系数＋排水系数＋采掘系数＋采暖系数",
        )
    return _processing_recipe(row)
