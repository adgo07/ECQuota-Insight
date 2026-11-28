"""化肥、化工与化纤标准的候选核算适配。"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, localcontext

from ..models import parse_decimal
from ..numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

_OUTPUT = ("output", "同期合格产品产量（t）")
_PURE = ("pure", "与实物产量对应的实测平均质量分数（%）")
_ACID_EQUIVALENT = ("pure", "加权折100%硫酸的当量比例（%，发烟硫酸当量可超过100）")
_ENERGY = ("energy", "生产、辅助及适用附属系统输入能源折标合计（kgce）")
_EXPORT = ("export", "符合统计口径的对外输出能源折标合计（kgce）")
_OIL_BALANCE = (
    ("energy", "统计界区输入能源折标合计（kgoe）"),
    ("export", "符合统计口径的对外输出能源折标合计（kgoe）"),
)
_SHARED_ELECTRICITY = ("electricity", "按条款计入的用电量（kWh）")
_FERTILIZER = "gb-21344-2023"
_OLD_ACID = "gb-29141-2012"
_ACID = "gb-29141-2024"
_REFINING = "gb-30251-2024"
_SILOXANE = "gb-30530-2024"
_DIISOCYANATE = "gb-31830-2024"
_PIGMENT = "gb-32051-2024"
_GLUCONATE = "gb-40878-2021"
_FORMALDEHYDE = "gb-46029-2025"
_FIBRE = "gb-36889-2025"

_REFINERY_FIELDS = [
    ("energy", "炼油装置、辅助系统及损失折标总量（kgoe，非炼油热交换另填）"),
    ("heat", "非炼油系统实际有效利用的热交换折标代数和（kgoe，输入为正）"),
    ("feed", "原油及外购原料油加工量（t）"),
    ("weighted_units", "附录C各装置计算基准量乘相应能量系数的合计（t）"),
    ("temperature", "统计期平均环境温度（℃）"),
    ("capacity", "炼油企业公称规模（t/a）"),
    ("rail", "槽车进厂原油（t）"),
    ("barge", "油驳进厂原油（t）"),
    ("tanker", "油轮进厂原油（t）"),
    ("pipeline", "管道进厂原油（t）"),
    ("pipe_length", "涉及用能的管道长度（km）"),
    ("wash", "洗槽车油品（t）"),
    ("steam", "炼油生产用汽总量（t）"),
    ("electricity", "炼油生产用电量（kWh）"),
]
# 附录F 表F.1，次序与同表牌号一致。
_PP_TYPES = (
    ("homo", "均聚"),
    ("random_very_low", "极低熔指无规共聚"),
    ("random_low", "低熔指无规共聚"),
    ("random_high", "高熔指无规共聚"),
    ("random_ternary", "三元无规共聚"),
    ("impact_very_low", "中抗冲共聚极低熔指"),
    ("impact_middle", "中抗冲共聚中熔指"),
    ("impact_high", "高抗冲共聚"),
    ("other", "其他特殊牌号"),
)
_PP_FACTORS = {
    "polypropylene-liquid": ("1.000", "1.411", "1.115", "0.987", "1.227", "1.455", "1.164", "1.508", "1.775"),
    "polypropylene-gas": ("1.000", "1.430", "1.107", "0.934", "1.391", "1.500", "1.208", "1.322"),
}
_FIBRE_DENSITIES = {
    **{f"pet-{route}-{kind}": value for route in ("direct", "chip")
       for kind, value in (("poy", "273"), ("fdy", "167"), ("industrial", "1110"), ("staple", "1.67"))},
    **{f"{category}-dty-{band}": "167" for category in ("pet", "recycled") for band in ("low", "mid", "high")},
    "recycled-poy": "273", "recycled-bottle-fdy": "167", "recycled-chip-fdy": "167",
    "viscose-staple": "1.67", "viscose-modal": "1.67", "viscose-filament": "133",
    "pa6-poy": "94.4", "pa6-fdy": "77.8", "pa6-filament-industrial": "1110", "pa6-dty": "77.8",
    "spandex": "44.4", "pp-fdy": "167", "pp-bcf": "3200",
}
_FIBRE_SPECIAL_EXCEPTIONS = {"bottle-pet", "pp-staple"}  # 6.2未明确给出这两者二次折标口径
_FIBRE_FIXED = {
    "pva-strong": dict(zip(("Q-11", "Q-12", "Q-13", "Q-14", "Q-15", "Q-16"),
                           ("1", "1.25", "1.75", "2.25", "2.75", "3.25"), strict=True)),
    "pva-soluble": dict(zip(("S-9", "S-8", "SS-7", "SS-6", "SS-5", "SS-4", "SS-3", "SS-2"),
                            ("1", "1.25", "2.75", "3.25", "3.55", "3.75", "3.95", "4.15"), strict=True)),
}
_RECYCLED_STAPLE = {
    "cotton": (("1.11", "1.56"), ("1.3", "1.15", "1")),
    "hollow-2d": (("5", "22.2"), ("1.25", "1", "1.25")),
    "hollow-3d": (("5", "16.7"), ("1.3", "1", "1.2")),
}


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    """明细以同期能源折标小计和原文产量口径为入口。"""
    if standard_id == _FERTILIZER:
        return _fertilizer_fields(row_key)
    if standard_id == _OLD_ACID:
        energy = [_SHARED_ELECTRICITY] if row_key.endswith("-electricity") else [_ENERGY, _EXPORT]
        return [*energy, _OUTPUT, _ACID_EQUIVALENT]
    if standard_id == _ACID:
        if row_key == "isp-enrichment":
            return [("energy", "二氧化硫提浓工序能源折标量（kgce）"), ("output", "对应二氧化硫质量（t）")]
        if row_key == "acetic-acid":
            return [_ENERGY, _EXPORT, _OUTPUT]
        return [_ENERGY, _EXPORT, _OUTPUT, _PURE if row_key == "nitric-acid" else _ACID_EQUIVALENT]
    if standard_id == _REFINING:
        if row_key == "refinery":
            return _REFINERY_FIELDS
        if row_key in _PP_FACTORS:
            return [*_OIL_BALANCE, *((key, f"{label}的合格聚丙烯产量（t）")
                     for key, label in _PP_TYPES[:len(_PP_FACTORS[row_key])])]
        if row_key in {"ethylene", "p-xylene"} or row_key.startswith("styrene-"):
            return [*_OIL_BALANCE, _OUTPUT]
        if row_key == "po-ethylbenzene":
            return [_ENERGY, _EXPORT, ("output", "合格环氧丙烷产量（t）"), ("co_output", "合格苯乙烯产量（t）")]
        return [_ENERGY, _EXPORT, _OUTPUT]
    if standard_id == _SILOXANE:
        return [
            (_ENERGY[0], "生产、辅助及附属系统综合能耗（kgce，已排除回用和向外输出能源）"),
            ("silicon", "外购硅粉量（t）"), ("silicon_rate", "当期硅粉单耗（kgce/t，无监测条件可留空）"),
            ("chloromethane", "外购氯甲烷量（t）"), ("chloromethane_rate", "当期氯甲烷单耗（kgce/t，无监测条件可留空）"),
            ("hydrolysate", "未转为环体或线性体的合格水解物（t）"),
            ("cyclic", "合格环体（t）"), ("linear", "合格线性体（t）"),
            ("external", "外售合格二甲基二氯硅烷（t）"),
            ("conversion", "当期外售二甲基二氯硅烷折算系数（无当期监测数据可留空）"),
        ]
    if standard_id == _DIISOCYANATE:
        return [("energy", "生产系统消耗折标合计（kgce）"),
                ("auxiliary", "辅助及附属生产系统消耗折标合计（kgce）"), _EXPORT, _OUTPUT]
    if standard_id == _PIGMENT:
        return [_ENERGY, _EXPORT, _OUTPUT, *(
            [("waste_acid", "输入用能中应单独统计的废酸浓缩用能（kgce）")] if row_key.startswith("tio2-") else []
        )]
    if standard_id == _GLUCONATE:
        return [_ENERGY, _OUTPUT]
    if standard_id == _FORMALDEHYDE:
        return [
            ("energy", "除原料甲醇外的输入能源折标合计（kgce）"),
            ("methanol", "作为原料的甲醇实物消耗量（t）"),
            ("methanol_rate", "实测甲醇折标系数（kgce/t，无实测条件可留空）"),
            _EXPORT, _OUTPUT, _PURE,
        ]
    if standard_id == _FIBRE:
        return _fibre_fields(row_key)
    return []


def _fertilizer_fields(row_key):
    if row_key == "ammonium-bicarbonate":
        return [
            ("electricity", "碳酸氢铵生产系统电耗（kWh）"),
            ("allocated", "分摊给碳酸氢铵的辅助及附属生产系统电耗（kWh）"),
            _OUTPUT, ("agreed", "符合规定的合同及自用产品折合产量（t）"),
        ]
    if row_key.startswith("ammonia-"):
        return [
            ("energy", "计入合成氨的输入能源折标合计（kgce，共用原料煤、燃料煤和电力另填）"), _EXPORT,
            ("output", "液氨计量产量（t，按最终产品折算填下列各项时留空）"),
            ("nitrogen", "最终化肥各批实物量乘实际含氮量累计（折纯氮t）"),
            ("aqueous", "回收氨水各批实物量乘实际含氨量累计（折纯氨t）"),
            ("own", "合成氨自用量（t）"), ("commercial", "商品液氨量（t）"),
            ("stock_change", "期末减期初氨库存（t）"),
            ("methanol_equivalent", "合产粗甲醇折100%产量（t，无合产填0或留空）"),
            ("joint_coal", "合产共用原料煤和燃料煤折标合计（kgce）"),
            ("joint_power", "合产共用电力折标（kgce）"),
        ]
    if row_key.startswith("urea-"):
        return [_ENERGY, _EXPORT, _OUTPUT, ("agreed", "符合规定的合同及自用产品折合产量（t，含氮不足46%作等氮量折算）")]
    if row_key.startswith(("map-", "dap-")):
        return [_ENERGY, _EXPORT, ("output", "符合规定的全部产品按实测浓度折100% P₂O₅产量（t）")]
    return [_ENERGY, _EXPORT, _OUTPUT, ("agreed", "符合规定的合同及自用产品产量（t）")]


def _fibre_fields(row_key):
    result = [("energy", "主要及辅助生产系统能源和耗能工质折标总量（kgce）"), _OUTPUT]
    if row_key in _FIBRE_DENSITIES or row_key == "recycled-staple":
        density = "名义" if row_key == "spandex" else "实测"
        result.append(("density", f"该批产品{density}线密度（dtex，多批规格折标后录入可比值）"))
    if row_key in _FIBRE_FIXED:
        result.append(("spec", "该批产品规格"))
    if row_key == "recycled-staple":
        result.append(("spec", "循环再利用涤纶短纤维产品类型"))
    if _has_fibre_special(row_key):
        result.append(("special", "同口径产量中需二次折标的部分（t）"))
    return result


def _has_fibre_special(row_key):
    return row_key not in _FIBRE_SPECIAL_EXCEPTIONS and row_key.startswith(
        ("pet-", "recycled-", "viscose-", "pa6-", "spandex", "pva-", "pp-", "bicomponent-polymer")
    )


def detail_options(standard_id, row_key, field_name):
    if standard_id == _FIBRE and field_name == "spec":
        if row_key == "recycled-staple":
            return [("cotton", "棉型"), ("hollow-2d", "二维中空"), ("hollow-3d", "三维中空")]
        return [(key, key) for key in _FIBRE_FIXED.get(row_key, {})]
    return []


def shared_fields(standard_id, group):
    if standard_id == _OLD_ACID:
        return "output", "pure"
    return ()


def validate_group(standard_id, entries):
    if standard_id != _OLD_ACID:
        return
    denominators = set()
    for row in entries.values():
        detail = row.get("detail")
        if detail is None:
            continue
        try:
            denominators.add((_number(detail, "output", required=True), _number(detail, "pure", required=True)))
        except (ValueError, TypeError):
            continue
    if len(denominators) > 1:
        raise ValueError("综合能耗与耗电必须使用相同报告期的硫酸产量和折纯口径")


def context_fields(standard_id, row_key):
    if standard_id == _FERTILIZER and row_key.startswith("potassium-"):
        result = [("granulated", "硫酸钾是否为造粒产品（0否，1是）")]
        if row_key == "potassium-mannheim":
            result.append(("cold_winter", "是否属于GB 50176寒冷地区且在冬季生产（0否，1是）"))
        return result
    return []


def context_options(standard_id, row_key, field_name):
    if field_name in dict(context_fields(standard_id, row_key)):
        return [("0", "否"), ("1", "是")]
    return []


def evaluated_limits(standard_id, row_key, limits, conditions):
    with localcontext(PROFILE.decimal_context()):
        shift = Decimal(0)
        for key, label in context_fields(standard_id, row_key):
            value = parse_decimal(conditions.get(key), field_name=label)
            if value not in (0, 1):
                raise ValueError(f"{label}只能填0或1")
            shift += value * (30 if key == "granulated" else 25)
        return [None if value is None else value + shift for value in limits]


def _number(data, key, *, required=False, signed=False, default="0"):
    value = data.get(key)
    if value in (None, "") and not required:
        return Decimal(default)
    result = parse_decimal(value, field_name="明细数值")
    if not signed and result < 0:
        raise ValueError("消耗量、产量或折算参数不能为负数")
    return result


def _divide(numerator, denominator):
    if denominator <= 0:
        raise ValueError("合格实物产量或折算后的分母必须大于0")
    return numerator / denominator


def _pure_output(data, output, *, acid_equivalent=False):
    concentration = _number(data, "pure", required=True)
    if concentration <= 0 or (not acid_equivalent and concentration > 100):
        raise ValueError("质量分数或折纯当量比例不符合计量范围")
    return output * concentration / 100


def _ammonia_output(data):
    if data.get("output") not in (None, ""):
        if any(_number(data, key, signed=(key == "stock_change"))
               for key in ("nitrogen", "aqueous", "own", "commercial", "stock_change")):
            raise ValueError("液氨表计产量和按最终含氮产品计算的产量须择一填写")
        return _number(data, "output", required=True)
    return (_number(data, "nitrogen") / (Decimal("0.82245") * Decimal("0.98"))
            + _number(data, "aqueous") / Decimal("0.98")
            + _number(data, "own") + _number(data, "commercial") + _number(data, "stock_change", signed=True))


def _fertilizer_calculation(row_key, data):
    if row_key == "ammonium-bicarbonate":
        energy = _number(data, "electricity", required=True) + _number(data, "allocated")
    else:
        energy = _number(data, "energy", required=True) - _number(data, "export")
    if row_key.startswith("ammonia-"):
        output = _ammonia_output(data)
        methanol = _number(data, "methanol_equivalent")
        for key, ratio in (("joint_coal", "1.06"), ("joint_power", "0.8")):
            joint = _number(data, key)
            if joint and methanol <= 0:
                raise ValueError("填写联产共用能耗时必须填写大于0的折纯甲醇产量")
            if joint:
                energy += joint * _divide(output, Decimal(ratio) * methanol + output)
        return _divide(energy, output)
    return _divide(energy, _number(data, "output", required=True) + _number(data, "agreed"))


def _refinery_calculation(data):
    energy = _number(data, "energy", required=True) + _number(data, "heat", signed=True)
    feed = _number(data, "feed", required=True)
    units = _divide(_number(data, "weighted_units", required=True), feed)
    capacity = _number(data, "capacity", required=True)
    if capacity <= 0:
        raise ValueError("炼油企业公称规模必须大于0")
    ancillary = Decimal("0.10") if capacity <= 1500000 else Decimal("0.05") if capacity < 5000000 else Decimal("0.02")
    pipeline = _number(data, "pipeline")
    pipe_length = _number(data, "pipe_length", required=bool(pipeline))
    storage_extra = sum(
        _number(data, key) * Decimal(value)
        for key, value in (("rail", "2.5"), ("barge", "1.6"), ("tanker", "0.7"), ("wash", "0.5"))
    ) + Decimal("0.015") * pipe_length * pipeline
    storage = (Decimal(3) + storage_extra / feed) / 10
    steam_loss = Decimal("2.85") * _number(data, "steam", required=True) / feed / 10
    electricity_loss = Decimal("0.0075") * _number(data, "electricity", required=True) / feed / 10
    temp = _number(data, "temperature", required=True, signed=True)
    coefficients = ("-0.0047172", "0.000029504", "0.00000074482", "0.0000000050165", "0.000000000022078")
    factor = Decimal("1.0704") + sum(
        Decimal(coefficient) * temp ** power for power, coefficient in enumerate(coefficients, start=1)
    )
    energy_factor = (units + storage + Decimal("0.03") + steam_loss + electricity_loss + ancillary * units) * factor
    return _divide(_divide(energy, feed), energy_factor)


def _siloxane_calculation(data):
    energy = _number(data, "energy", required=True)
    for key, default in (("silicon", "27.5"), ("chloromethane", "79.7")):
        amount = _number(data, key)
        rate = _number(data, f"{key}_rate", default=default)
        if amount and rate <= 0:
            raise ValueError("外购原料有实际消耗时，采用的单位能耗必须大于0")
        energy += amount * rate
    external = _number(data, "external")
    coefficient = _number(data, "conversion", default="0.56")
    if external and coefficient <= 0:
        raise ValueError("计入外售二甲基二氯硅烷时，折算系数必须大于0")
    output = sum(_number(data, key) for key in ("hydrolysate", "cyclic", "linear")) + external * coefficient
    return _divide(energy, output)


def _fibre_calculation(row_key, data):
    output = _number(data, "output", required=True)
    special = _number(data, "special")
    if special > output:
        raise ValueError("需二次折标的部分不能超过同期合格产量")
    factor = Decimal(1)
    if row_key in _FIBRE_DENSITIES:
        density = _number(data, "density", required=True)
        base = Decimal(_FIBRE_DENSITIES[row_key])
        factor = _divide(base, density) if density <= base else Decimal(1)
    elif row_key == "recycled-staple":
        density = _number(data, "density", required=True)
        if density <= 0:
            raise ValueError("线密度必须大于0")
        spec = data.get("spec")
        if spec not in _RECYCLED_STAPLE:
            raise ValueError("请选择表14列明的循环再利用涤纶短纤维类型")
        boundaries, factors = _RECYCLED_STAPLE[spec]
        index = sum(density > Decimal(boundary) for boundary in boundaries)
        factor = Decimal(factors[index])
    elif row_key in _FIBRE_FIXED:
        table = _FIBRE_FIXED[row_key]
        spec = data.get("spec")
        if spec not in table:
            raise ValueError("请选择表18列明的维纶规格")
        factor = Decimal(table[spec])
    return _divide(_number(data, "energy", required=True), output * factor + special * factor * Decimal("0.2"))


def calculate(standard_id: str, row_key: str, data: Mapping[str, str]) -> Decimal:
    """按标准的计算路径返回可直接比较的 Decimal 值。"""
    with localcontext(PROFILE.decimal_context()):
        if standard_id == _FERTILIZER:
            return _fertilizer_calculation(row_key, data)
        if standard_id == _REFINING and row_key == "refinery":
            return _refinery_calculation(data)
        if standard_id == _SILOXANE:
            return _siloxane_calculation(data)
        if standard_id == _FIBRE:
            return _fibre_calculation(row_key, data)
        if standard_id == _OLD_ACID and row_key.endswith("-electricity"):
            return _divide(_number(data, "electricity", required=True),
                           _pure_output(data, _number(data, "output", required=True), acid_equivalent=True))

        energy = _number(data, "energy", required=True) - _number(data, "export")
        if standard_id == _REFINING and row_key in _PP_FACTORS:
            output = sum(_number(data, key) * Decimal(rate)
                         for (key, _), rate in zip(_PP_TYPES, _PP_FACTORS[row_key]))
            return _divide(energy, output)

        output = _number(data, "output", required=True) + _number(data, "co_output")
        if standard_id in {_OLD_ACID, _FORMALDEHYDE} or (
            standard_id == _ACID and row_key not in {"isp-enrichment", "acetic-acid"}
        ):
            output = _pure_output(data, output, acid_equivalent=standard_id == _OLD_ACID or row_key.startswith("acid-"))
        if standard_id == _DIISOCYANATE:
            energy += _number(data, "auxiliary")
        if standard_id == _PIGMENT and row_key.startswith("tio2-"):
            waste_acid = _number(data, "waste_acid", required=True)
            if waste_acid > _number(data, "energy", required=True):
                raise ValueError("废酸浓缩用能不能超过计入该项的输入能源总量")
            energy -= waste_acid
        if standard_id == _FORMALDEHYDE:
            methanol_rate = _number(data, "methanol_rate", default="679.4")
            if methanol_rate <= 0:
                raise ValueError("原料甲醇折标系数必须大于0")
            energy += _number(data, "methanol", required=True) * methanol_rate
        return _divide(energy, output)
