"""重金属、矿选和硅材料等标准的候选试算明细。"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, ROUND_HALF_EVEN, localcontext

from ..models import parse_decimal
from ..numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

_HEAVY = "gb-25323-2023"
_CONCENTRATE = "gb-29145-2023"
_RARE_EARTH = "gb-29435-2025"
_RARE_EARTH_2012 = "gb-29435-2012"
_POLYSILICON_GERMANIUM = "gb-29447-2026"
_POLYSILICON_GERMANIUM_2022 = "gb-29447-2022"
_TITANIUM = "gb-29448-2022"
_GOLD = "gb-32032-2024"
_GRAPHITE_FLUORITE = "gb-45549-2025"
_CRYSTAL = "gb-47835-2026"
_PHOSPHORUS = "gb-21345-2024"

# GB 25323 表4及注3。每组依次为1级、2级和3级上限。
_ZINC_LIMITS = {
    "zinc-secondary-oxide": ((2500, 2800, 3000), (2200, 2500, 2800), (1300, 1600, 2000)),
    "zinc-secondary-roasted": ((2800, 3130, 3350), (2500, 2830, 3150), (1600, 1930, 2350)),
}
_TITANIUM_MIXED = {
    "sponge-mixed": ("半流程海绵钛", "全流程海绵钛", (4400, 4820, 5080)),
    "ingot-mixed": ("两次熔炼钛锭", "三次熔炼钛锭", (790, 910, 1100)),
}
# GB 29145 附录C：按选矿比精确查表。
_TUNGSTEN_FACTORS = dict(zip(
    range(610, 249, -30),
    ("2.18", "2.07", "1.96", "1.86", "1.75", "1.64", "1.54", "1.43",
     "1.32", "1.21", "1.11", "1.00", "0.89"),
    strict=True,
))
_MOLYBDENUM_FACTORS = dict(zip(
    range(730, 329, -50),
    ("1.70", "1.58", "1.47", "1.35", "1.23", "1.12", "1.00", "0.88", "0.78"),
    strict=True,
))
# GB 47835 表3、表4。半片的原料二次折标另按6.3.3执行。
_WHOLE_WAFERS = (
    ("210×182", "1.00"), ("183.75×182.20", "0.88"), ("192×182.20", "0.92"),
    ("199×182.30", "0.95"), ("210×210", "1.15"),
)
_HALF_WAFERS = (
    ("105×182", "1.00"), ("96×182.20", "0.92"), ("99.50×182.30", "0.95"), ("105×210", "1.15"),
)
_WAFER_TYPES = (
    ("whole", "整片", _WHOLE_WAFERS, "1.00"),
    ("bar_half", "方棒半片", _HALF_WAFERS, "0.65"),
    ("edge_half", "边皮料半片", _HALF_WAFERS, "1.00"),
)

_ENERGY = ("energy", "生产、辅助及附属系统折标总量（kgce）")
_NET = ("energy", "按对应统计界区核定的折标净能耗（kgce）")
_EXPORT = ("export", "按条款允许扣除的二次能源回收外供折标量（kgce）")
_OUTPUT_T = ("output", "报告期口径内合格产量（t）")
_OUTPUT_KG = ("output", "报告期口径内合格产量（kg）")
_PHOSPHORUS_FIELDS = (
    ("carbon", "按式（3）核定的还原剂综合能耗（kgce）"),
    ("furnace", "黄磷电炉实际加热电量（kWh）"),
    ("p2o5", "配合炉料五氧化二磷加权质量分数（%）"),
    ("fe2o3", "配合炉料三氧化二铁加权质量分数（%）"),
    ("co2", "配合炉料二氧化碳加权质量分数（%）"),
    ("other", "除还原剂和电炉电耗外生产折标量（kgce）"),
    ("allocated", "辅助及附属系统能耗与损失摊入量（kgce）"),
    ("export", "界区外供折标量（kgce，余热发电按等价值）"),
    ("output", "符合GB/T 7816的黄磷量（t）"),
    ("acid", "按式（9）核定的泥磷制磷酸折合黄磷量（t）"),
    ("chemicals", "按式（10）核定的泥磷制其他化学品折合黄磷量（t）"),
    ("imported_mud", "按式（8）须扣除的外购泥磷折合黄磷量（t）"),
)


def _wafer_fields():
    result = [_ENERGY]
    for key, name, sizes, _ in _WAFER_TYPES:
        result.extend(
            (f"{key}_{i}", f"{name} {size} mm合格产量（百万片，未生产可留空）")
            for i, (size, _) in enumerate(sizes, start=1)
        )
    result.append(("other", "未列举规格可比产量合计（百万片，已含原料二次折标，可留空）"))
    return result


def _concentrate_factors(row_key):
    if row_key.endswith("-tungsten"):
        return _TUNGSTEN_FACTORS
    return _MOLYBDENUM_FACTORS if row_key.startswith("moly-") else None


def context_options(standard_id, row_key, key):
    if standard_id == _POLYSILICON_GERMANIUM and key == "purchased_core":
        return [("0", "无外购硅芯"), ("1", "有外购硅芯")]
    return []


def detail_options(standard_id, row_key, key):
    if standard_id == _GOLD and key == "casting":
        return [("1", "人工铸锭"), ("2", "全自动设备铸锭")]
    if standard_id == _CONCENTRATE and key == "concentration_ratio":
        return [(str(ratio), str(ratio)) for ratio in sorted(_concentrate_factors(row_key) or ())]
    return []


def context_fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == _HEAVY and row_key in _ZINC_LIMITS:
        return [("zinc_percent", "入炉二次资源的锌质量分数（%，填5至12）")]
    if standard_id == _POLYSILICON_GERMANIUM and row_key.startswith("polysilicon-"):
        return [("purchased_core", "外购硅芯（无填0，有填1）")]
    if standard_id == _TITANIUM and row_key in _TITANIUM_MIXED:
        base, other, _ = _TITANIUM_MIXED[row_key]
        return [("output_base", f"{base}合格产量（t）"), ("output_other", f"{other}合格产量（t）")]
    return []


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == _HEAVY:
        output = (
            ("output", "合格富集氧化锌或焙砂所含金属锌量（t）")
            if row_key in _ZINC_LIMITS or row_key == "zinc-enriched-oxide-roasted"
            else ("output", "按对应附录核定的合格统计产量（t）")
        )
        return [_NET, output]
    if standard_id == _CONCENTRATE:
        base = [_ENERGY, _EXPORT, ("output", "按6.1.4.2折算的合格产量（t）")]
        if _concentrate_factors(row_key):
            base.append(("concentration_ratio", "选矿比（原矿量÷精矿量，按附录C表点）"))
        return base
    if standard_id == _RARE_EARTH:
        return [
            ("energy", "按稀土元素含量分摊后，三系统折标总量（tce）"),
            ("export", "按6.1.2.5核定的外供或非生产用途回收能量（tce）"), _OUTPUT_T,
        ]
    if standard_id == _RARE_EARTH_2012:
        return [
            ("energy", "按5.1核定的产品工艺净折标量（tce，已扣适用的回收余热）"),
            ("allocated", "该产品分摊的间接综合能耗和损耗折标量（tce）"), _OUTPUT_T,
        ]
    if standard_id in (_POLYSILICON_GERMANIUM, _POLYSILICON_GERMANIUM_2022):
        if standard_id == _POLYSILICON_GERMANIUM_2022 and row_key == "polysilicon-trichlorosilane":
            return [
                _ENERGY, _OUTPUT_KG,
                ("trichlorosilane", "外购三氯氢硅（kg）"),
                ("hydrogen", "外购氢气（m³，0℃、1个标准大气压）"),
                ("silicon_core", "外购硅芯（kg）"),
                ("sold_energy", "按式（3）核定的外售原材料及中间产品折标量（kgce）"),
            ]
        if standard_id == _POLYSILICON_GERMANIUM and row_key.startswith("polysilicon-"):
            return [
                _ENERGY, _OUTPUT_KG, ("purchased_energy", "按式（3）核定的外购原辅材料及中间产品折标量（kgce）"),
                ("sold_energy", "按式（3）核定的外售原辅材料及中间产品折标量（kgce）"),
            ]
        return [_ENERGY, ("output", "合格产品所含锗金属量（kg）")]
    if standard_id == _TITANIUM:
        return [_ENERGY, _EXPORT, _OUTPUT_T]
    if standard_id == _GOLD:
        if row_key.startswith("refining-"):
            return [
                _NET, ("output", "符合GB/T 4134的合格金锭产量（kg）"),
                ("casting", "铸锭方式（人工填1，全自动设备填2）"),
            ]
        if row_key.startswith("mining-"):
            return [_NET, ("output", "金矿开采企业坑口出矿量（t）"),
                    ("factor_sum", "按附录C核定的开采系数之和（不适用填0）")]
        return [_NET, ("output", "选冶处理矿量（t）"),
                ("factor_sum", "按附录D核定的选冶系数之和（不适用填0）")]
    if standard_id == _GRAPHITE_FLUORITE:
        return [_ENERGY, _OUTPUT_T]
    if standard_id == _CRYSTAL:
        return _wafer_fields() if row_key == "single-crystal-wafer" else [_ENERGY, _OUTPUT_KG]
    if standard_id == _PHOSPHORUS and row_key == "yellow-phosphorus-electric":
        return list(_PHOSPHORUS_FIELDS)
    return []


def _validate_gold_factor(raw):
    value = parse_decimal(raw, field_name="附录系数之和")
    _positive(1 + value, "1 加附录系数之和")


def _validate_phosphorus_fraction(raw):
    value = parse_decimal(raw, field_name="配合炉料五氧化二磷加权质量分数")
    if not 0 < value <= 100:
        raise ValueError("须大于0%且不超过100%")
    if value in (Decimal("0.5"), Decimal("3.5"), Decimal(8)):
        raise ValueError("该值使式（4）分母为零")


def field_rules(standard_id: str, row_key: str, key: str, kind: str) -> dict:
    rules = {"domain": "nonnegative", "required": True}
    if kind == "context":
        if key == "zinc_percent":
            rules.update(minimum=Decimal(5), maximum=Decimal(12))
        return rules
    if key == "output" and standard_id != _PHOSPHORUS:
        rules["domain"] = "positive"
    if key == "factor_sum":
        rules.update(domain=None, validate_text=_validate_gold_factor)
    if standard_id == _CRYSTAL and row_key == "single-crystal-wafer" and key != "energy":
        rules["required"] = False
    if standard_id == _PHOSPHORUS and key in {"p2o5", "fe2o3", "co2"}:
        rules["maximum"] = Decimal(100)
        if key == "p2o5":
            rules["validate_text"] = _validate_phosphorus_fraction
    return rules


def detail_from_conditions(standard_id: str, row_key: str) -> dict[str, tuple[tuple[str, ...], Decimal]]:
    if standard_id == _TITANIUM and row_key in _TITANIUM_MIXED:
        return {"output": (("output_base", "output_other"), Decimal(1))}
    return {}


def _read(values: Mapping[str, str], key: str, label: str, *, allow_negative=False) -> Decimal:
    value = values.get(key)
    if (value is None or value == "") and label.endswith("可留空）"):
        return Decimal(0)
    number = parse_decimal(value, field_name=label)
    if number < 0 and not allow_negative:
        raise ValueError(f"{label}须为非负值")
    return number


def _positive(value: Decimal, label: str) -> Decimal:
    if value <= 0:
        raise ValueError(f"{label}须大于0")
    return value


def _specific(numerator: Decimal, output: Decimal) -> Decimal:
    if numerator < 0:
        raise ValueError("净能耗为负值，请核对统计边界与外供扣除")
    return numerator / _positive(output, "计算所用产量或折算产量")


def evaluated_limits(standard_id, row_key, limits, conditions):
    """对有现场条件的限额计算实际适用值，保留全值。"""
    labels = dict(context_fields(standard_id, row_key))
    with localcontext(PROFILE.decimal_context()):
        values = {key: _read(conditions, key, label) for key, label in labels.items()}
        if standard_id == _HEAVY and row_key in _ZINC_LIMITS:
            zinc = values["zinc_percent"]
            if not Decimal(5) <= zinc <= Decimal(12):
                raise ValueError("表4只规定5%至12%含锌量的限额，超出范围暂不能判定")
            low, mid, high = _ZINC_LIMITS[row_key]
            if zinc <= 8:
                start, end, left, right = 5, 8, low, mid
            else:
                start, end, left, right = 8, 12, mid, high
            return [
                Decimal(a) + (zinc - start) * (b - a) / (end - start)
                for a, b in zip(left, right, strict=True)
            ]
        if standard_id == _TITANIUM and row_key in _TITANIUM_MIXED:
            _, _, second_limits = _TITANIUM_MIXED[row_key]
            first, second = values["output_base"], values["output_other"]
            total = _positive(first + second, "两类合格品总产量")
            return [(a * first + b * second) / total for a, b in zip(limits, second_limits, strict=True)]
        if standard_id == _POLYSILICON_GERMANIUM and row_key.startswith("polysilicon-"):
            if values["purchased_core"] not in (0, 1):
                raise ValueError("请以0或1填写是否外购硅芯")
            if values["purchased_core"] == 1:
                raise ValueError("外购硅芯对3级限额的折算尺度待确认，本情形暂不能判定")
        return limits


def validate_group(standard_id: str, entries: Mapping[str, Mapping]) -> None:
    if standard_id != _TITANIUM:
        return
    for key, entry in entries.items():
        if key not in _TITANIUM_MIXED or entry.get("detail") is None:
            continue
        detail = entry["detail"]
        conditions = entry.get("conditions", {})
        labels = dict(context_fields(standard_id, key))
        if not ({"output_base", "output_other"} <= conditions.keys() and "output" in detail):
            continue
        with localcontext(PROFILE.decimal_context()):
            total = sum((_read(conditions, field, label) for field, label in labels.items()), Decimal(0))
            if total != _read(detail, *_OUTPUT_T):
                raise ValueError("明细合格产量须与两类生产方式的合格产量合计一致")


def prepare_actual(standard_id: str, row_key: str, actual: Decimal) -> Decimal:
    """在比较前按 GB 32032 §6.2 与 GB/T 8170 一次修约。"""
    if standard_id != _GOLD:
        return actual
    with localcontext(PROFILE.decimal_context()):
        return actual.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _wafer_output(numbers: Mapping[str, Decimal]) -> Decimal:
    result = numbers["other"]
    for key, _, sizes, material_factor in _WAFER_TYPES:
        product_output = sum(
            (numbers[f"{key}_{index}"] * Decimal(size_factor)
             for index, (_, size_factor) in enumerate(sizes, start=1)),
            Decimal(0),
        )
        result += product_output * Decimal(material_factor)
    return result


def _phosphorus(numbers: Mapping[str, Decimal]) -> Decimal:
    output = numbers["output"] + numbers["acid"] + numbers["chemicals"] - numbers["imported_mud"]
    phosphorus, iron, carbon_dioxide = (numbers[key] for key in ("p2o5", "fe2o3", "co2"))
    if not 0 < phosphorus <= 100 or iron + carbon_dioxide + phosphorus > 100:
        raise ValueError("五氧化二磷质量分数须为正；炉料的五氧化二磷、三氧化二铁和二氧化碳合计不可超过100%")
    if phosphorus in (Decimal("0.5"), Decimal("3.5"), Decimal(8)):
        raise ValueError("所填五氧化二磷质量分数使式（4）分母为零")
    adjustment = (
        Decimal(170000) / (phosphorus - Decimal("0.5"))
        + (Decimal(7750) / (phosphorus - 8) - 76) * iron
        + (Decimal(3200) / (phosphorus - Decimal("3.5")) + 8) * carbon_dioxide
        - 7234
    )
    furnace = (numbers["furnace"] - adjustment * output) * Decimal("0.1229")
    if furnace < 0:
        raise ValueError("修正电炉折标量为负值，请核对炉料组成、产量及电炉电量")
    energy = numbers["carbon"] + furnace + numbers["other"] + numbers["allocated"] - numbers["export"]
    return _specific(energy, _positive(output, "扣除外购泥磷后的黄磷折合产量"))


def calculate(standard_id: str, row_key: str, values: Mapping[str, str]) -> Decimal:
    """计算符合所选标准统计边界的单位能耗，保留比较前数值。"""
    required = fields(standard_id, row_key)
    if not required:
        raise ValueError("所选评价对象暂无明细计算路径")
    with localcontext(PROFILE.decimal_context()):
        numbers = {
            key: _read(values, key, label, allow_negative=(key == "factor_sum"))
            for key, label in required
        }
        if standard_id == _PHOSPHORUS:
            return _phosphorus(numbers)
        energy = numbers["energy"] - numbers.get("export", Decimal(0))
        if standard_id == _CRYSTAL and row_key == "single-crystal-wafer":
            output = _positive(_wafer_output(numbers), "所有规格合计的可比硅片产量")
            return _specific(energy, output)
        output = _positive(numbers["output"], dict(required)["output"])
        if standard_id == _RARE_EARTH_2012:
            energy += numbers["allocated"]
        if standard_id == _POLYSILICON_GERMANIUM_2022 and row_key == "polysilicon-trichlorosilane":
            purchased_energy = (
                numbers["trichlorosilane"] * Decimal("0.43")
                + numbers["hydrogen"] * Decimal("0.25")
                + numbers["silicon_core"] * Decimal("6.88")
            )
            energy += purchased_energy - numbers["sold_energy"]
        if standard_id == _CONCENTRATE:
            factors = _concentrate_factors(row_key)
            if factors is not None:
                factor = factors.get(numbers["concentration_ratio"])
                if factor is None:
                    raise ValueError("选矿比未列于附录C，明细暂不能判定，请使用已有依据的核定可比能耗")
                return _specific(energy, output) / Decimal(factor)
        if standard_id == _POLYSILICON_GERMANIUM and row_key.startswith("polysilicon-"):
            energy += numbers["purchased_energy"] - numbers["sold_energy"]
        if standard_id == _GOLD:
            if row_key.startswith("refining-"):
                if numbers["casting"] not in (1, 2):
                    raise ValueError("铸锭方式须为1（人工）或2（全自动设备）")
                output *= Decimal("1.10") if numbers["casting"] == 2 else Decimal(1)
            else:
                factor = _positive(1 + numbers["factor_sum"], "1加附录系数之和")
                output *= factor
        return _specific(energy, output)
