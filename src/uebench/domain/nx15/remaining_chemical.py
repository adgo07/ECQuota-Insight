"""化肥、化工与化纤标准的候选核算适配。"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, localcontext

from ..models import parse_decimal
from ..numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

_OUTPUT = ("output", "同期合格产品产量（t）")
_ACETIC_OUTPUT = ("acetic_equivalent", "同期合格冰醋酸折100%醋酸产量（t）")
_PURE = ("pure", "与实物产量对应的实测平均质量分数（%）")
_ACID_EQUIVALENT = ("pure", "加权折100%硫酸的当量比例（%，发烟硫酸当量可超过100）")
_NON_FUMING_ACID = ("pure", "加权折100%硫酸的当量比例（%）")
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
_AMMONIA_PRODUCT_KEYS = ("nitrogen", "aqueous", "own", "commercial", "stock_change")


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
            return [_ENERGY, _EXPORT, _ACETIC_OUTPUT]
        concentration = _PURE if row_key == "nitric-acid" else (
            _ACID_EQUIVALENT if "-fuming" in row_key else _NON_FUMING_ACID
        )
        return [_ENERGY, _EXPORT, _OUTPUT, concentration]
    if standard_id == _REFINING:
        if row_key == "refinery":
            return _REFINERY_FIELDS
        if row_key in _PP_FACTORS:
            return [*_OIL_BALANCE, *((key, f"{label}的合格聚丙烯产量（t，未生产可留空）")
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
            ("output", "液氨表计产量（t）"),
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
        result.append(("density", f"该批产品{density}线密度（dtex）"))
    if row_key in _FIBRE_FIXED:
        result.append(("spec", "该批产品规格"))
    if row_key == "recycled-staple":
        result.append(("spec", "循环再利用涤纶短纤维产品类型"))
    if _has_fibre_special(row_key):
        result.append(("special", "上述合格产量中需二次折标的实物产量（t）"))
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


def detail_variants(standard_id, row_key):
    if standard_id == _FERTILIZER and row_key.startswith("ammonia-"):
        return [
            ("按液氨仪表计量", ("output",)),
            ("按最终含氮产品折算", _AMMONIA_PRODUCT_KEYS),
        ]
    return []


def field_rules(standard_id, row_key, key, kind):
    if kind != "detail" or key == "spec":
        return {}
    required = key in {
        "energy", "pure", "density", "feed", "weighted_units", "temperature",
        "capacity", "steam", "electricity", "waste_acid", "methanol", _ACETIC_OUTPUT[0],
    }
    positive = key in {"pure", "density", "feed", "capacity", _ACETIC_OUTPUT[0]}
    if key == "output":
        required = not row_key.startswith("ammonia-")
        # 这些路径的分母还可以包含单独填报的合格产量。
        positive = not (row_key.startswith(("urea-", "potassium-"))
                        or row_key in {"ammonium-bicarbonate", "po-ethylbenzene"})
    if standard_id == _FORMALDEHYDE and key == "methanol_rate":
        positive = True
    signed = key in {"heat", "temperature", "stock_change"}
    rules = {"domain": "positive" if positive else None if signed else "nonnegative",
             "required": required}
    if key == "pure" and (standard_id == _FORMALDEHYDE or row_key == "nitric-acid"):
        rules["maximum"] = Decimal(100)
    return rules


def field_dependencies(standard_id, row_key, key, kind):
    if kind == "detail" and standard_id == _REFINING and row_key == "refinery" and key == "pipe_length":
        return [("pipeline", "gt", "0")]
    return []


def normalize_detail(standard_id, row_key, detail):
    if standard_id == _ACID and row_key == "acetic-acid" and "output" in detail:
        raise ValueError(f"请重新填写{_ACETIC_OUTPUT[1]}，旧明细记录的是实物产量")
    return detail


def shared_fields(standard_id, group):
    if standard_id == _OLD_ACID:
        return "output", "pure"
    return ()


def validate_group(standard_id, entries):
    if standard_id != _OLD_ACID:
        return
    denominators = []
    for row in entries.values():
        detail = row.get("detail")
        if detail is None:
            continue
        try:
            pair = tuple(parse_decimal(detail.get(key), field_name=label) for key, label in (_OUTPUT, _ACID_EQUIVALENT))
        except (ValueError, TypeError):
            continue
        if all(value > 0 for value in pair):
            denominators.append(pair)
    if len(denominators) == 2:
        for index, label in enumerate(("硫酸实物产量", "硫酸折纯当量比例")):
            if denominators[0][index] != denominators[1][index]:
                raise ValueError(f"综合能耗与耗电必须使用相同报告期的{label}")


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
            raw = conditions.get(key)
            if raw in (None, ""):
                raise ValueError(f"请选择{label}")
            value = parse_decimal(raw, field_name=label)
            if value not in (0, 1):
                raise ValueError(f"{label}只能填0或1")
            shift += value * (30 if key == "granulated" else 25)
        return [None if value is None else value + shift for value in limits]


def _detail_values(standard_id, row_key, data):
    row_fields = fields(standard_id, row_key)
    if not row_fields:
        raise ValueError("所选评价对象暂无明细计算路径")
    values = {}
    for key, label in row_fields:
        raw = data.get(key)
        if detail_options(standard_id, row_key, key):
            if not isinstance(raw, str):
                raise ValueError(f"请选择{label}")
            values[key] = raw
            continue
        rules = field_rules(standard_id, row_key, key, "detail")
        if raw in (None, ""):
            if rules["required"]:
                raise ValueError(f"请填写{label}")
            continue
        number = parse_decimal(raw, field_name=label)
        if rules["domain"] == "positive" and number <= 0:
            raise ValueError(f"{label}必须大于0")
        if rules["domain"] == "nonnegative" and number < 0:
            raise ValueError(f"{label}不能为负数")
        if "maximum" in rules and number > rules["maximum"]:
            raise ValueError(f"{label}超出计量范围，不能大于{rules['maximum']}%")
        values[key] = number
    return values


def _number(data, key, *, default="0"):
    return data[key] if key in data else Decimal(default)


def _divide(numerator, denominator, label="合格产量"):
    if denominator <= 0:
        raise ValueError(f"{label}必须大于0")
    return numerator / denominator


def _pure_output(data, output):
    return output * data["pure"] / 100


def _ammonia_output(data):
    if "output" in data:
        if any(_number(data, key) for key in _AMMONIA_PRODUCT_KEYS):
            raise ValueError("液氨表计产量和按最终含氮产品计算的产量须择一填写")
        return data["output"]
    if not any(key in data for key in _AMMONIA_PRODUCT_KEYS):
        raise ValueError("请填写液氨表计产量，或填写用于折算的最终含氮产品数据")
    return (_number(data, "nitrogen") / (Decimal("0.82245") * Decimal("0.98"))
            + _number(data, "aqueous") / Decimal("0.98")
            + _number(data, "own") + _number(data, "commercial") + _number(data, "stock_change"))


def _fertilizer_calculation(row_key, data):
    if row_key == "ammonium-bicarbonate":
        energy = data["electricity"] + _number(data, "allocated")
    else:
        energy = data["energy"] - _number(data, "export")
    if row_key.startswith("ammonia-"):
        output = _ammonia_output(data)
        methanol = _number(data, "methanol_equivalent")
        for key, ratio in (("joint_coal", "1.06"), ("joint_power", "0.8")):
            joint = _number(data, key)
            if joint and methanol <= 0:
                raise ValueError("填写合产共用能耗时，合产粗甲醇折100%产量必须大于0")
            if joint:
                energy += joint * _divide(output, Decimal(ratio) * methanol + output)
        return _divide(energy, output, "按所选方法确定的液氨产量")
    return _divide(energy, data["output"] + _number(data, "agreed"), "合格产量与合同及自用折合产量之和")


def _refinery_calculation(data):
    energy = data["energy"] + _number(data, "heat")
    feed = data["feed"]
    units = _divide(data["weighted_units"], feed, "原油及外购原料油加工量")
    capacity = data["capacity"]
    ancillary = Decimal("0.10") if capacity <= 1500000 else Decimal("0.05") if capacity < 5000000 else Decimal("0.02")
    pipeline = _number(data, "pipeline")
    if pipeline and "pipe_length" not in data:
        raise ValueError("填写管道进厂原油量后，请填写涉及用能的管道长度（km）")
    pipe_length = _number(data, "pipe_length")
    storage_extra = sum(
        _number(data, key) * Decimal(value)
        for key, value in (("rail", "2.5"), ("barge", "1.6"), ("tanker", "0.7"), ("wash", "0.5"))
    ) + Decimal("0.015") * pipe_length * pipeline
    storage = (Decimal(3) + storage_extra / feed) / 10
    steam_loss = Decimal("2.85") * data["steam"] / feed / 10
    electricity_loss = Decimal("0.0075") * data["electricity"] / feed / 10
    temp = data["temperature"]
    coefficients = ("-0.0047172", "0.000029504", "0.00000074482", "0.0000000050165", "0.000000000022078")
    factor = Decimal("1.0704") + sum(
        Decimal(coefficient) * temp ** power for power, coefficient in enumerate(coefficients, start=1)
    )
    energy_factor = (units + storage + Decimal("0.03") + steam_loss + electricity_loss + ancillary * units) * factor
    return _divide(energy / feed, energy_factor, "炼油能量系数（请核对环境温度、加工量及各装置折算量）")


def _siloxane_calculation(data):
    energy = data["energy"]
    for key, default in (("silicon", "27.5"), ("chloromethane", "79.7")):
        amount = _number(data, key)
        rate = _number(data, f"{key}_rate", default=default)
        if amount and rate <= 0:
            label = "硅粉" if key == "silicon" else "氯甲烷"
            raise ValueError(f"填写外购{label}量后，当期{label}单耗必须大于0")
        energy += amount * rate
    external = _number(data, "external")
    coefficient = _number(data, "conversion", default="0.56")
    if external and coefficient <= 0:
        raise ValueError("计入外售二甲基二氯硅烷时，折算系数必须大于0")
    output = sum(_number(data, key) for key in ("hydrolysate", "cyclic", "linear")) + external * coefficient
    return _divide(energy, output, "水解物、环体、线性体及外售折算产量之和")


def _fibre_calculation(row_key, data):
    output = data["output"]
    special = _number(data, "special")
    if special > output:
        raise ValueError("需二次折标的部分不能超过同期合格产量")
    factor = Decimal(1)
    if row_key in _FIBRE_DENSITIES:
        density = data["density"]
        base = Decimal(_FIBRE_DENSITIES[row_key])
        factor = _divide(base, density) if density <= base else Decimal(1)
    elif row_key == "recycled-staple":
        density = data["density"]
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
    return _divide(data["energy"], output * factor + special * factor * Decimal("0.2"))


def calculate(standard_id: str, row_key: str, data: Mapping[str, str]) -> Decimal:
    """按标准的计算路径返回可直接比较的 Decimal 值。"""
    with localcontext(PROFILE.decimal_context()):
        data = _detail_values(standard_id, row_key, data)
        if standard_id == _FERTILIZER:
            return _fertilizer_calculation(row_key, data)
        if standard_id == _REFINING and row_key == "refinery":
            return _refinery_calculation(data)
        if standard_id == _SILOXANE:
            return _siloxane_calculation(data)
        if standard_id == _FIBRE:
            return _fibre_calculation(row_key, data)
        if standard_id == _OLD_ACID and row_key.endswith("-electricity"):
            return _divide(data["electricity"], _pure_output(data, data["output"]))

        energy = data["energy"] - _number(data, "export")
        if standard_id == _ACID and row_key == "acetic-acid":
            return _divide(energy, data[_ACETIC_OUTPUT[0]], _ACETIC_OUTPUT[1])
        if standard_id == _REFINING and row_key in _PP_FACTORS:
            output = sum(_number(data, key) * Decimal(rate)
                         for (key, _), rate in zip(_PP_TYPES, _PP_FACTORS[row_key]))
            return _divide(energy, output, "各牌号折算产量之和")

        output = data["output"] + _number(data, "co_output")
        if standard_id in {_OLD_ACID, _FORMALDEHYDE} or (
            standard_id == _ACID and row_key not in {"isp-enrichment", "acetic-acid"}
        ):
            output = _pure_output(data, output)
        if standard_id == _DIISOCYANATE:
            energy += _number(data, "auxiliary")
        if standard_id == _PIGMENT and row_key.startswith("tio2-"):
            waste_acid = data["waste_acid"]
            if waste_acid > data["energy"]:
                raise ValueError("废酸浓缩用能不能超过计入该项的输入能源总量")
            energy -= waste_acid
        if standard_id == _FORMALDEHYDE:
            methanol_rate = _number(data, "methanol_rate", default="679.4")
            energy += data["methanol"] * methanol_rate
        if standard_id == _REFINING and row_key == "po-ethylbenzene":
            return _divide(energy, output, "合格环氧丙烷和苯乙烯产量之和")
        return _divide(energy, output)
