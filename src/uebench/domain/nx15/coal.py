"""宁夏增补标准的煤矿、煤化工和铁合金核算适配。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal, localcontext

from ..models import parse_decimal
from ..numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1

_NET = ("net", "按本路径统计的生产综合能耗（kgce）")
_ENERGY_IN = ("energy_in", "按本路径计入的输入能源折标总量（kgce）")
_ENERGY_OUT = ("energy_out", "按本路径计入的输出能源折标总量（kgce）")
_OUTPUT = ("output", "报告期合格产品产量（t）")
_BASE_MASS = ("output", "报告期合格铁合金实物产量（t）")
_COMMON_MINING = [
    ("net", "煤炭生产能源消费量（kgce）"),
    ("output", "报告期原煤产量（t）"),
]
_MINING = {
    "underground": [
        ("mechanization", "可机械化采出的产量比例（%）"),
        ("transport", "运输距离（km）"),
        ("gas", "矿井瓦斯等级（1低瓦斯无抽放，2低瓦斯有抽放，3高瓦斯，4突出矿井）"),
        ("inflow", "矿井涌水量（m³/h）"),
        ("capacity", "单井生产能力（Mt/a）"),
    ],
    "surface": [
        ("method", "开采工艺（1连续，2半连续，3间断）"),
        ("strip", "剥采比（按表C.2口径）"),
        ("elevation", "平均高差（m）"),
        ("transport", "平均运距（m）"),
        ("capacity", "单矿（坑）生产能力（Mt/a）"),
    ],
}
# 品种、产品主要元素基准成分、入炉矿基准品位、每百分点修正量、最低铬铁比。
_ALLOYS = {
    "ferrosilicon": ("Si", "75", "98", "40", None),
    "high-carbon-ferromanganese-electric": ("Mn", "65", "39", "50", None),
    "ferromanganese-silicon": ("Mn＋Si", "82", "36", "100", None),
    "low-carbon-ferromanganese-silicon": ("Mn＋Si", "87", "38", "100", None),
    "micro-carbon-ferromanganese": ("Mn", "78", "44", "30", None),
    "high-carbon-ferrochromium": ("Cr", "50", "40", "80", "2.2"),
    "charge-ferrochromium": ("Cr", "50", "40", "80", "1.5"),
    "medium-low-carbon-ferrochromium": ("Cr", "50", "48", "35", None),
    "blast-furnace-ferromanganese": ("Mn", "65", "37", "30", None),
}
_METHANOL = {
    "methanol-bituminous", "methanol-anthracite-continuous",
    "methanol-anthracite-intermittent", "methanol-lignite", "methanol-natural-gas",
    "methanol-coke-oven-gas",
}
_ACTIVATED_CARBON = {
    f"{kind}-{scope}-feedstock"
    for kind in ("columnar", "briquetted", "raw-coal-crushed", "activated-coke")
    for scope in ("with", "without")
}
_CARBON_OUTPUT = ("output", "已按附录B折算的标准产品产量（t，与分档产量二选一）")
_CARBON_FACTORS = tuple(zip(
    (f"spec_{number:02d}" for number in range(1, 16)),
    map(Decimal, ("1.82", "1.67", "1.54", "1.43", "1.18", "1.08", "1.00", "0.91",
                  "0.80", "0.69", "0.61", "0.51", "0.44", "0.40", "0.38")),
    strict=True,
))
_CARBON_ADSORPTION = tuple(range(30, 101, 5))
_CARBON_IODINE = (600, *range(700, 1351, 50))


def _activated_carbon_fields(row_key: str) -> list[tuple[str, str]]:
    if row_key.startswith("activated-coke-"):
        return [_NET, ("output", "合格活性焦实物产量（t，折算系数为1）")]
    if row_key.startswith("columnar-"):
        label, limits, unit = "四氯化碳吸附率", _CARBON_ADSORPTION, "%"
    else:
        label, limits, unit = "碘吸附值", _CARBON_IODINE, " mg/g"
    intervals = [f"{low}≤{label}<{high}{unit}" for low, high in zip(limits, limits[1:])]
    intervals.append(f"{label}≥{limits[-1]}{unit}")
    return [
        _NET, _CARBON_OUTPUT,
        *((key, f"{interval}的合格产量（t，未生产可留空）")
          for (key, _), interval in zip(_CARBON_FACTORS, intervals, strict=True)),
    ]


def _alloy_route(row_key: str) -> tuple[str, str] | None:
    product, _, metric = row_key.rpartition("-")
    if product not in _ALLOYS:
        return None
    primary = "coke" if product == "blast-furnace-ferromanganese" else "electricity"
    return (product, metric) if metric in {"comprehensive", primary} else None


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    """给出特定判级行所需的明细参数，源数据单位标在字段标签中。"""
    if standard_id == "gb-29445-2025" and row_key in _MINING:
        return [*_COMMON_MINING, *_MINING[row_key]]
    if standard_id == "gb-29995-2024":
        if row_key == "semi-coke":
            return [_NET, ("output", "合格兰炭产量（t）"), ("coal", "投入原料煤量（t）")]
        if row_key in _ACTIVATED_CARBON:
            return _activated_carbon_fields(row_key)
    if standard_id == "gb-30180-2024":
        includes_feedstock = row_key in {"mto-with-feedstock", "mtp-with-feedstock"}
        if includes_feedstock:
            balance = [
                ("energy_in", "含原料的输入能源折标总量（kgce）"),
                ("energy_out", "乙烯、丙烯及其他能源产品输出折标总量（kgce，不含外供回收）"),
                ("recovery", "实际外供回收利用能量（kgce）"),
            ]
        else:
            balance = [
                ("energy_in", "输入能源折标总量（kgce，按附录D剔除非能源用途产品的原料用能）"),
                ("energy_out", "非原料用能形成的输出能源折标量（kgce，不含外供回收）"),
                ("recovery", "非原料用能形成且实际外供回收利用的能量（kgce）"),
            ]
        if includes_feedstock or row_key in {"mto-without-feedstock", "mtp-without-feedstock"}:
            return [*balance, ("ethylene", "乙烯产量（t）"), ("propylene", "丙烯产量（t）")]
        if row_key == "synthetic-natural-gas":
            return [*balance, ("output", "合格煤制天然气产量（m³）")]
        if row_key in {"direct-liquefaction", "indirect-liquefaction"}:
            return [*balance, ("output", "本路线规定的六项液化产品折算合计产量（toe）")]
    if standard_id == "gb-29436-2023":
        if row_key in _METHANOL:
            return [_ENERGY_IN, _ENERGY_OUT, ("output", "按附录D统计的合格甲醇产量（t）")]
        if row_key in {"ethylene-glycol-coal", "ethylene-glycol-syngas"}:
            return [_ENERGY_IN, _ENERGY_OUT, ("output", "工业级及以上的合格乙二醇产量（t）")]
        if row_key == "ethylene-glycol-ethylene":
            return [
                _ENERGY_IN, _ENERGY_OUT, ("meg", "合格单乙二醇产量（t）"),
                ("deg", "合格二乙二醇产量（t）"), ("teg", "合格三乙二醇产量（t）"),
                ("eo", "环氧乙烷产量（t）"),
            ]
        if row_key == "dimethyl-ether":
            return [
                ("energy_in", "除原料甲醇外的输入能源折标总量（kgce）"),
                ("methanol", "原料甲醇折100%的质量（kg）"),
                ("energy_out", "外供输出能源折标总量（kgce，不含二甲醚产品）"),
                _OUTPUT,
            ]
    if standard_id == "gb-21341-2022" and (route := _alloy_route(row_key)):
        product, metric = route
        result = [_BASE_MASS, ("composition", f"合格产品{_ALLOYS[product][0]}实际成分（%）")]
        if metric == "comprehensive":
            return [
                *result, ("smelt", "冶炼电力能源折标量（kgce）"),
                ("carbon", "碳质还原剂折标量（kgce）"),
                ("power", "生产加工动力能源折标量（kgce）"),
                ("recovery", "二次能源回收并外供折标量（kgce）"),
            ]
        name = "焦炭消耗量（kg）" if metric == "coke" else "冶炼电耗（kWh）"
        result += [("actual", name), ("ore", "入炉矿实际品位（%）")]
        if _ALLOYS[product][4] is not None:
            result.append(("ratio", "入炉矿铬铁比"))
        return result
    return []


def shared_fields(standard_id: str, group: str) -> tuple[str, ...]:
    """铁合金双指标共用报告期合格实物产量及实际成分。"""
    if standard_id == "gb-21341-2022" and group in _ALLOYS:
        return "output", "composition"
    return ()


def detail_options(standard_id: str, row_key: str, key: str) -> list[tuple[str, str]]:
    if standard_id != "gb-29445-2025":
        return []
    if key == "gas":
        return [("1", "低瓦斯无抽放"), ("2", "低瓦斯有抽放"), ("3", "高瓦斯"), ("4", "突出矿井")]
    if key == "method":
        return [("1", "连续"), ("2", "半连续"), ("3", "间断")]
    return []


def field_rules(standard_id: str, row_key: str, key: str, kind: str) -> dict:
    rules = {"domain": "positive" if key in {"output", "coal", "composition"} else "nonnegative",
             "required": True}
    if key in {"mechanization", "composition", "ore"}:
        rules["maximum"] = Decimal(100)
    if key == "composition" and row_key.startswith("charge-ferrochromium-"):
        rules.update(minimum=Decimal(45), maximum=Decimal(52))
    if key == "ratio":
        route = _alloy_route(row_key)
        if route is not None and (minimum := _ALLOYS[route[0]][4]) is not None:
            rules["minimum"] = Decimal(minimum)
    if standard_id == "gb-29995-2024" and key.startswith("spec_"):
        rules["required"] = False
    return rules


def detail_variants(standard_id: str, row_key: str) -> list[tuple[str, tuple[str, ...]]]:
    if standard_id != "gb-29995-2024" or row_key not in _ACTIVATED_CARBON or row_key.startswith("activated-coke-"):
        return []
    return [
        ("填入已折算的标准产品产量", ("output",)),
        ("按附录 B 的分档产量折算", tuple(key for key, _ in _CARBON_FACTORS)),
    ]


def normalize_detail(standard_id: str, row_key: str, detail: Mapping) -> Mapping:
    """兼容旧活性炭明细仅提交已折算产量的键集。"""
    if standard_id == "gb-29995-2024" and row_key in _ACTIVATED_CARBON and set(detail) == {"net", "output"}:
        return {**dict.fromkeys((key for key, _ in _CARBON_FACTORS), ""), **detail}
    return detail


def validate_group(standard_id: str, entries: Mapping[str, Mapping]) -> None:
    """校验两项有效铁合金明细的原始产量与成分是否一致。"""
    if standard_id != "gb-21341-2022":
        return
    distinct_inputs = []
    for row_key, entry in entries.items():
        detail = entry.get("detail")
        route = _alloy_route(row_key)
        if not detail or route is None:
            continue
        try:
            output = _positive(parse_decimal(detail.get("output"), field_name=_BASE_MASS[1]), _BASE_MASS[1])
            composition = _alloy_composition(
                route[0], parse_decimal(detail.get("composition"), field_name="合格产品主要元素实际成分")
            )
        except (ValueError, TypeError):
            # 缺项或无效值由该项计算提示，另一项仍可独立判定。
            continue
        distinct_inputs.append((output, composition))
    if len(distinct_inputs) == 2:
        (left_output, left_composition), (right_output, right_composition) = distinct_inputs
        if left_output != right_output:
            raise ValueError("同一品种的两项指标须使用相同的合格铁合金实物产量")
        if left_composition != right_composition:
            raise ValueError("同一品种的两项指标须使用相同的合格产品主要元素实际成分")


def _step(value: Decimal, breaks: Sequence[tuple[str, str]], tail: str, *, inclusive: bool = False) -> Decimal:
    for threshold, coefficient in breaks:
        boundary = Decimal(threshold)
        if value < boundary or inclusive and value == boundary:
            return Decimal(coefficient)
    return Decimal(tail)


def _choice(value: Decimal, choices: Mapping[int, str], label: str) -> Decimal:
    if value not in choices:
        raise ValueError(f"请选择有效的{label}序号")
    return Decimal(choices[int(value)])


def _positive(value: Decimal, label: str) -> Decimal:
    if value <= 0:
        raise ValueError(f"{label}须大于0")
    return value


def _percentage(value: Decimal, label: str) -> Decimal:
    if value < 0 or value > 100:
        raise ValueError(f"{label}须在0%至100%之间")
    return value


def _unit_balance(energy: Decimal, output: Decimal) -> Decimal:
    return energy / _positive(output, "产品产量")


def _mining(row_key: str, numbers: Mapping[str, Decimal]) -> Decimal:
    if row_key == "underground":
        mechanization = _percentage(numbers["mechanization"], "可机械化采出率")
        coefficients = (
            _step(mechanization, [("30", ".12"), ("60", ".13"), ("90", ".15")], ".16"),
            _step(numbers["transport"], [("10", ".04")], ".02", inclusive=True),
            _choice(numbers["gas"], {1: ".12", 2: ".09", 3: ".07", 4: ".05"}, "矿井瓦斯等级"),
            _step(numbers["inflow"], [("180", ".19"), ("600", ".17"), ("2100", ".15")], ".13",
                  inclusive=True),
            _step(numbers["capacity"], [(".9", ".37")], ".49"),
        )
    else:
        coefficients = (
            _choice(numbers["method"], {1: ".24", 2: ".18", 3: ".13"}, "开采工艺"),
            _step(numbers["strip"], [("6", ".24"), ("10", ".19")], ".13", inclusive=True),
            _step(numbers["elevation"], [("40", ".19"), ("80", ".15")], ".10", inclusive=True),
            _step(numbers["transport"], [("2000", ".16"), ("4000", ".13")], ".10", inclusive=True),
            _step(numbers["capacity"], [("4", ".10"), ("10", ".13")], ".17"),
        )
    return _unit_balance(numbers["net"] * sum(coefficients), numbers["output"])


def _semi_coke(numbers: Mapping[str, Decimal]) -> Decimal:
    output = _positive(numbers["output"], "合格兰炭产量")
    coal = _positive(numbers["coal"], "投入原料煤量")
    # 表 C.1 在收率分界处换档。交叉乘积仅用于选档，保留输入的全部有效位。
    with localcontext() as comparison:
        comparison.prec = max(len(output.as_tuple().digits), len(coal.as_tuple().digits)) + 3
        output_times_100 = output * 100
        correction = next((deduction for percent, deduction in ((50, 15), (55, 12), (60, 9),
                                                                 (65, 6), (70, 3))
                           if output_times_100 < coal * percent), 0)
    return _unit_balance(numbers["net"], output) - correction


def _activated_carbon(required: Sequence[tuple[str, str]], values: Mapping[str, str]) -> Decimal:
    supplied = {}
    for key, label in required:
        if values.get(key) not in (None, ""):
            number = parse_decimal(values[key], field_name=label)
            if number < 0:
                raise ValueError(f"{label}须为非负值")
            supplied[key] = number
    if "net" not in supplied:
        raise ValueError("请填写生产综合能耗")
    if "output" in supplied:
        if len(supplied) != 2:
            raise ValueError("已折算标准产品产量与分档产量须择一填写")
        output = _positive(supplied["output"], dict(required)["output"])
    elif len(required) == 2:
        raise ValueError("请填写合格活性焦实物产量")
    else:
        masses = [(supplied[key], factor) for key, factor in _CARBON_FACTORS if key in supplied]
        total = sum((mass for mass, _ in masses), Decimal(0))
        if total <= 0:
            raise ValueError("请填写大于0的已折算标准产品产量，或至少一档大于0的合格产量")
        average_factor = sum((mass * factor for mass, factor in masses), Decimal(0)) / total
        output = total / average_factor
    return _unit_balance(supplied["net"], output)


def _alloy_composition(product: str, value: Decimal) -> Decimal:
    composition = _positive(_percentage(value, "合格产品主要元素实际成分"), "实际成分")
    if product == "charge-ferrochromium" and not 45 <= composition <= 52:
        raise ValueError("炉料级铬铁的合格产品铬含量须在45%至52%之间")
    return composition


def _alloy_output(product, composition, mass):
    return _alloy_composition(product, composition) * mass / Decimal(_ALLOYS[product][1])


def detail_trace(standard_id, key, values):
    route = _alloy_route(key)
    if standard_id != "gb-21341-2022" or route is None:
        return {}
    product, metric = route
    _, base, ore_base, step, _ = _ALLOYS[product]
    mass = parse_decimal(values["output"], field_name="合格实物产量")
    assay = parse_decimal(values["composition"], field_name="实际成分")
    output = _alloy_output(product, assay, mass)
    calculation = (f"({values['smelt']} + {values['carbon']} + {values['power']} − {values['recovery']}) ÷ {output}"
                   if metric == "comprehensive" else
                   f"{values['actual']} ÷ {output} + ({values['ore']} − {ore_base}) × {step}")
    return {"合格基准产量": f"{mass} × {assay} ÷ {base} = {output} t", "指标计算式": calculation}


def _alloy(route: tuple[str, str], numbers: Mapping[str, Decimal]) -> Decimal:
    product, metric = route
    _, _, ore_base, step, ratio = _ALLOYS[product]
    base_output = _alloy_output(product, numbers["composition"], numbers["output"])
    if metric == "comprehensive":
        net = numbers["smelt"] + numbers["carbon"] + numbers["power"] - numbers["recovery"]
        return _unit_balance(net, base_output)
    ore = _percentage(numbers["ore"], "入炉矿实际品位")
    if ratio is not None and numbers["ratio"] < Decimal(ratio):
        raise ValueError(f"铬铁比低于表列适用值{ratio}，当前无法判定该指标")
    return _unit_balance(numbers["actual"], base_output) + (ore - Decimal(ore_base)) * Decimal(step)


def calculate(standard_id: str, row_key: str, values: Mapping[str, str]) -> Decimal:
    """计算用于既定标准行判级的单位产品指标。组成输入沿用该行原文口径。"""
    required = fields(standard_id, row_key)
    if not required:
        raise ValueError("所选评价对象暂无明细计算路径")
    if standard_id == "gb-29995-2024" and row_key in _ACTIVATED_CARBON:
        with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
            return _activated_carbon(required, values)
    numbers = {key: parse_decimal(values.get(key), field_name=label) for key, label in required}
    for key, label in required:
        if numbers[key] < 0:
            raise ValueError(f"{label}须为非负值")
    with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
        if standard_id == "gb-29445-2025":
            return _mining(row_key, numbers)
        if standard_id == "gb-29995-2024":
            return _semi_coke(numbers)
        if standard_id == "gb-21341-2022":
            route = _alloy_route(row_key)
            assert route is not None
            return _alloy(route, numbers)
        numerator = numbers["energy_in"] - numbers["energy_out"]
        if standard_id == "gb-30180-2024":
            numerator -= numbers["recovery"]
            output = (numbers["ethylene"] + numbers["propylene"]) if "ethylene" in numbers else numbers["output"]
        elif row_key == "ethylene-glycol-ethylene":
            output = (
                numbers["meg"] * Decimal("0.71") + numbers["deg"] * Decimal("0.83")
                + numbers["teg"] * Decimal("0.878") + numbers["eo"]
            )
        else:
            output = numbers["output"]
            if row_key == "dimethyl-ether":
                numerator += numbers["methanol"] * Decimal("0.6794")
        return _unit_balance(numerator, output)
