"""烧碱、电石、纯碱、橡胶及聚甲醛标准的候选明细计算。"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, localcontext

from ..models import parse_decimal
from ..numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1

_CAUSTIC_MINIMUM = {
    "caustic-liquid-30": Decimal("30"),
    "caustic-liquid-45": Decimal("45"),
    "caustic-solid": Decimal("98"),
}
_PVC = {
    f"pvc-{route}-{kind}"
    for route in ("carbide", "ethylene", "combined", "jiang-zhong", "monomer")
    for kind in ("general", "paste")
}
_MONOMER_PVC = {"pvc-monomer-general", "pvc-monomer-paste"}
_POLYMERIZATION = ("downstream_net", "该型树脂氯乙烯聚合单元折标净能耗（kgce）")
_PVC_OUTPUT = ("output", "该型树脂合格产量（t）")
_METHANE_RECYCLE = {"methane-chloride-methyl", "methane-chloride-chloroform"}
_METHANE = _METHANE_RECYCLE | {"methane-chloride-no-entry"}
_CARBIDE = {"calcium-carbide-energy", "calcium-carbide-electricity"}
_PVA = {"pva-acetylene", "pva-ethylene"}
_CHEMICALS = {
    "vinyl-acetate-acetylene", "vinyl-acetate-ethylene", "bdo-acetaldehyde",
    "bdo-maleic", "bdo-allyl", "dicyandiamide", "cyanamide-30", "cyanamide-50",
}
_SODA_ASH = {
    f"{route}-{kind}"
    for route in ("ammonia", "soda-ash", "soda-ash-sun-dried", "natural-carbonation", "natural-evaporation")
    for kind in ("light", "heavy")
}
_TYRES = {"all-steel-radial", "semi-steel-radial", "earthmover", "bias"}
_CARBON_BLACK = {"carbon-black-excluding-feedstock", "carbon-black-including-feedstock"}
_POM = {"polyoxymethylene-existing", "polyoxymethylene-new", "polyoxymethylene-advanced"}

# GB 21343 表C.1和 GB 29449 表3的规范性实物产量折算系数。
_PVA_FACTORS = {
    "100-27": "1.000", "100-27H": "1.032", "100-31H": "1.070", "100-37H": "1.101",
    "100-50H": "1.151", "100-60H": "1.239", "088-20": "1.009", "088-35": "1.072",
    "088-50": "1.224", "100-35": "1.050", "100-60": "1.187", "100-70": "1.233",
}
_CARBON_FACTORS = {
    "N100": "1.438", "N200": "1.250", "N220": "1.129", "N234": "1.231",
    "N300": "1.125", "N326": "0.995", "N330": "1.000", "N339": "1.027",
    "N375": "1.031", "N500": "0.958", "N539": "0.947", "N550": "0.964",
    "N600": "0.925", "N660": "0.933", "N700": "0.958", "natural-gas": "3.250",
}

_OUTPUT = ("output", "报告期合格产品实物产量（t）")
_ENERGY_IN = ("energy_in", "生产、辅助及附属系统折标输入合计（kgce）")
_ENERGY_OUT = ("energy_out", "按所选界区扣除的实际外供能源折标量（kgce）")
_CARBIDE_OUTPUT = (
    ("output", "报告期合格电石炉前实际产量（t）"),
    ("gas_yield", "合格电石实测发气量（L/kg）"),
)
_CARBON_ENERGY = (
    ("energy_in", "各系统折标输入合计（kgce，排除原料用能）"),
    ("energy_out", "实际外供能源折标量（kgce，排除外送尾气含能）"),
)


def _quantity_fields(factors: Mapping[str, str]) -> list[tuple[str, str]]:
    return [
        (key, f"{'天然气半补强炭黑' if key == 'natural-gas' else key}合格品产量（t，未生产可留空）")
        for key in factors
    ]


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    """返回路径的统计边界参数；所有输入以标签所示量纲提交。"""
    if standard_id == "gb-21257-2024":
        if row_key in _CAUSTIC_MINIMUM:
            return [
                ("upstream_net", "电解单元折标净能耗（kgce，按规定扣除外供氢与回收量）"),
                ("downstream_net", "该规格烧碱加工单元折标净能耗（kgce）"),
                _OUTPUT,
                ("concentration", "该规格合格烧碱产量加权平均质量分数（%）"),
                ("total_output", "报告期全部规格合格烧碱产量（t，折100%氢氧化钠）"),
            ]
        if row_key in _MONOMER_PVC:
            return [_POLYMERIZATION, _PVC_OUTPUT]
        if row_key in _PVC:
            return [
                ("upstream_net", "氯乙烯生产单元折标净能耗（kgce）"),
                _POLYMERIZATION, _PVC_OUTPUT,
                ("total_output", "通用和糊用型树脂合格总产量（t，含该型）"),
            ]
        if row_key in _METHANE:
            result = [("energy_in", "生产、辅助及附属系统折标输入（kgce，不含四氯化碳转化）"),
                      _ENERGY_OUT]
            if row_key in _METHANE_RECYCLE:
                result.append(("conversion", "四氯化碳进入生产系统的转化用能（kgce）"))
            return [
                *result, ("methylene_chloride", "二氯甲烷合格产量（t）"),
                ("chloroform", "三氯甲烷合格产量（t）"),
            ]
    if standard_id == "gb-21343-2023":
        if row_key == "calcium-carbide-energy":
            return [*_CARBIDE_OUTPUT, _ENERGY_IN, _ENERGY_OUT]
        if row_key == "calcium-carbide-electricity":
            return [
                *_CARBIDE_OUTPUT, ("electricity", "电炉电量（kWh，含工艺及烧炉眼）"),
                ("calcium", "氧化钙原料总钙平均质量分数（%）"),
            ]
        if row_key in _PVA:
            return [_ENERGY_IN, _ENERGY_OUT, *_quantity_fields(_PVA_FACTORS)]
        if row_key in _CHEMICALS:
            return [_ENERGY_IN, _ENERGY_OUT, _OUTPUT]
    if standard_id == "gb-29140-2024" and row_key in _SODA_ASH:
        if row_key.endswith("-light"):
            return [
                _ENERGY_IN, _ENERGY_OUT, ("output", "合格轻质纯碱产量（t，按式（2）Mq）"),
                ("to_heavy", "生产重质纯碱所耗轻质纯碱量（t，含自产碱液折实物量）"),
            ]
        return [_ENERGY_IN, _ENERGY_OUT, ("output", "合格重质纯碱产量（t）")]
    if standard_id == "gb-29449-2024":
        if row_key in _TYRES:
            return [_ENERGY_IN, _ENERGY_OUT, ("output", "合格轮胎实测质量（t）")]
        if row_key in _CARBON_BLACK:
            result = list(_CARBON_ENERGY)
            if row_key == "carbon-black-including-feedstock":
                result += [
                    ("feedstock", "作为原料的能源折标量（kgce）"),
                    ("tail_gas", "符合扣除规定的外送尾气可燃组分折标量（kgce）"),
                ]
            return [*result, *_quantity_fields(_CARBON_FACTORS)]
    if standard_id == "gb-29438-2012" and row_key in _POM:
        return [_ENERGY_IN, _ENERGY_OUT, ("output", "报告期袋装入库聚甲醛产量（t）")]
    return []


def shared_fields(standard_id: str, group: str) -> tuple[str, ...]:
    """两个电石指标共用折标产量，两种炭黑口径共用产量与基础能源。"""
    if standard_id == "gb-21343-2023" and group == "calcium-carbide":
        return tuple(key for key, _ in _CARBIDE_OUTPUT)
    if standard_id == "gb-29449-2024" and group == "carbon-black":
        return "energy_in", "energy_out", *_CARBON_FACTORS
    return ()


def field_rules(standard_id: str, row_key: str, key: str, kind: str) -> dict:
    if kind != "detail":
        return {}
    additive_output = row_key in _SODA_ASH and row_key.endswith("-light")
    positive = key in {"gas_yield", "total_output"} or (key == "output" and not additive_output)
    rules = {
        "domain": "positive" if positive else "nonnegative",
        "required": key not in _PVA_FACTORS and key not in _CARBON_FACTORS,
    }
    if key == "concentration":
        rules.update(minimum=_CAUSTIC_MINIMUM[row_key], maximum=Decimal(100))
    elif key == "calcium":
        rules["maximum"] = Decimal(100)
    return rules


def normalize_detail(standard_id: str, row_key: str, detail: Mapping) -> Mapping:
    """兼容旧单体法明细的零上游及合法总产量。"""
    old_keys = {"upstream_net", "downstream_net", "output", "total_output"}
    if standard_id != "gb-21257-2024" or row_key not in _MONOMER_PVC or set(detail) != old_keys:
        return detail
    if parse_decimal(detail["upstream_net"], field_name="氯乙烯生产用能") != 0:
        raise ValueError("单体法生产界区从氯乙烯进入聚合单元开始，不能计入氯乙烯生产用能")
    total = _positive(parse_decimal(detail["total_output"], field_name="全部合格产量"), "全部合格产量")
    if parse_decimal(detail["output"], field_name=_PVC_OUTPUT[1]) > total:
        raise ValueError("该型号的合格产量不可大于对应合格总产量")
    return {"downstream_net": detail["downstream_net"], "output": detail["output"]}


def _read_number(values: Mapping[str, str], key: str, label: str) -> Decimal:
    value = values.get(key)
    if value in (None, ""):
        if key in _PVA_FACTORS or key in _CARBON_FACTORS:
            return Decimal(0)
        raise ValueError(f"请填写{label}")
    number = parse_decimal(value, field_name=label)
    if number < 0:
        raise ValueError(f"{label}须为非负值")
    return number


def validate_group(standard_id: str, entries: Mapping[str, Mapping]) -> None:
    """校验双指标使用同一报告期和同一统计界区的公共明细。"""
    entry_keys = set(entries)
    if standard_id == "gb-21343-2023" and entry_keys == _CARBIDE:
        group = "calcium-carbide"
    elif standard_id == "gb-29449-2024" and entry_keys == _CARBON_BLACK:
        group = "carbon-black"
    else:
        return
    details = [entry.get("detail") for entry in entries.values()]
    if not all(details):
        return
    left, right = details
    labels = dict(fields(standard_id, next(iter(entries))))
    for key in shared_fields(standard_id, group):
        try:
            comparison = (_read_number(left, key, labels[key]), _read_number(right, key, labels[key]))
        except (TypeError, ValueError):
            # 明细错误由单项计算报告，另一项仍可独立试算。
            continue
        if group == "calcium-carbide" and 0 in comparison:
            # 折标产量不成立的明细由单指标报告，另一指标仍可独立试算。
            continue
        if comparison[0] != comparison[1]:
            raise ValueError(f"两项指标的{labels[key]}须一致")


def _positive(value: Decimal, label: str) -> Decimal:
    if value <= 0:
        raise ValueError(f"{label}须大于0")
    return value


def _specific(numerator: Decimal, denominator: Decimal, label: str = "合格产量") -> Decimal:
    if numerator < 0:
        raise ValueError("核算结果为负值，请核对统计边界、计量方向和外供扣除")
    return numerator / _positive(denominator, label)


def _weighted_output(numbers: Mapping[str, Decimal], factors: Mapping[str, str]) -> Decimal:
    return sum((numbers[key] * Decimal(coefficient) for key, coefficient in factors.items()), Decimal(0))


def _allocated_energy(row_key: str, numbers: Mapping[str, Decimal]) -> Decimal:
    product = numbers["output"]
    if row_key in _CAUSTIC_MINIMUM:
        concentration = numbers["concentration"]
        minimum = _CAUSTIC_MINIMUM[row_key]
        if not minimum <= concentration <= Decimal(100):
            raise ValueError(f"所选规格的合格烧碱质量分数须在{minimum}%至100%之间")
        product = product * concentration / Decimal(100)
    total_output = _positive(numbers["total_output"], "全部合格产量")
    if product > total_output:
        raise ValueError("该规格或型号的合格产量不可大于对应合格总产量，请核对两者的统计范围")
    share = product / total_output
    return _specific(numbers["upstream_net"] * share + numbers["downstream_net"], product)


def _carbide_energy(row_key: str, numbers: Mapping[str, Decimal]) -> Decimal:
    output = numbers["output"] * numbers["gas_yield"] / Decimal(300)
    if row_key == "calcium-carbide-energy":
        return _specific(numbers["energy_in"] - numbers["energy_out"], output, "电石折标产量")
    calcium = numbers["calcium"]
    if calcium > 100:
        raise ValueError("氧化钙原料总钙平均质量分数须在0%至100%之间")
    lower, upper = Decimal("88.5"), Decimal("90.5")
    calcium = min(max(calcium, lower), upper)
    corrected = numbers["electricity"] / _positive(output, "电石折标产量") + (calcium - upper) * Decimal(30)
    if corrected < 0:
        raise ValueError("修正后电炉电耗为负值，请核对电量、产量和总钙含量")
    return corrected


def calculate(standard_id: str, row_key: str, values: Mapping[str, str]) -> Decimal:
    """按候选业务映射计算全值单位产品指标。"""
    required = fields(standard_id, row_key)
    if not required:
        raise ValueError("所选评价对象暂无明细计算路径")
    numbers = {key: _read_number(values, key, label) for key, label in required}
    with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
        if row_key in _MONOMER_PVC:
            upstream = parse_decimal(values.get("upstream_net", "0"), field_name="氯乙烯生产用能")
            if upstream != 0:
                raise ValueError("单体法生产界区从氯乙烯进入聚合单元开始，不能计入氯乙烯生产用能")
            return _specific(numbers["downstream_net"], numbers["output"])
        if row_key in _CAUSTIC_MINIMUM or row_key in _PVC:
            return _allocated_energy(row_key, numbers)
        if row_key in _CARBIDE:
            return _carbide_energy(row_key, numbers)
        numerator = numbers["energy_in"] - numbers["energy_out"]
        if row_key in _METHANE:
            output = numbers["methylene_chloride"] + numbers["chloroform"]
            if row_key in _METHANE_RECYCLE:
                numerator += numbers["conversion"]
        elif row_key in _PVA:
            output = _weighted_output(numbers, _PVA_FACTORS)
        elif row_key in _CARBON_BLACK:
            output = _weighted_output(numbers, _CARBON_FACTORS)
            if row_key == "carbon-black-including-feedstock":
                numerator += numbers["feedstock"] - numbers["tail_gas"]
        else:
            output = numbers["output"]
            if row_key in _SODA_ASH and row_key.endswith("-light"):
                output += numbers["to_heavy"]
        return _specific(numerator, output)
