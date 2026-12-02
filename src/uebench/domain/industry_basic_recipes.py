"""产业试算中可以从同期产量、组分和其他计量值推导的参数。"""

from decimal import Decimal, localcontext
from functools import partial

from .basic_parameters import BasicInput, BasicRecipe
from .gold_basic_inputs import gold_factors
from .nx15.process_chemistry import _CAUSTIC_MINIMUM, _PVC
from .nx15.remaining_metals import _concentrate_factors
from .refinery_basic_inputs import REFINERY_UNITS


def _ratio(numerator, denominator, unit, *, percent=False, reference=None, fallback=True, instructions=""):
    return BasicRecipe(
        "percent" if percent else "ratio",
        (BasicInput(*numerator), BasicInput(*denominator, allow_zero=False, reference=reference,
                                           allow_manual_fallback=fallback)),
        unit, instructions,
    )


def _fold(amount, component, *, unit="t", percent=True, instructions="", scale="1"):
    return BasicRecipe(
        "sum_products",
        (BasicInput(amount, "t"), BasicInput(component, "%" if percent else "",
                                            maximum="100" if percent else None,
                                            scale="0.01" if percent else "1")),
        unit, instructions, scale=scale,
    )


def _allocated(rows):
    result = Decimal(0)
    for index, (energy, part, total) in enumerate(rows, 1):
        if part > total:
            raise ValueError(f"第 {index} 行的本指标分摊基数不能超过总分摊基数。")
        result += energy * part / total
    return result


def _allocation(system, basis, unit="kgce", basis_unit=""):
    return BasicRecipe(
        "special_sum",
        (BasicInput(system, unit),
         BasicInput(f"本工序在分摊范围内的{basis}", basis_unit),
         BasicInput(f"分摊范围内同口径的总{basis}", basis_unit, allow_zero=False)),
        unit, "只填同一统计期和规定边界内的公共用能，各行的分摊基数与总基数须采用同一计量单位。",
        calculator=_allocated, formula="各项公共用能×本工序适用基数÷同口径总基数，再累计",
    )


def _concentrate_ratio(row_key, rows):
    ore, concentrate = rows[0]
    with localcontext() as validation:
        # 表点为三位整数。校验等式时保留乘积的全部有效数字，避免误将相邻值当作表点。
        validation.prec = max(validation.prec, len(concentrate.as_tuple().digits) + 3)
        for point in _concentrate_factors(row_key):
            if ore == concentrate * point:
                return Decimal(point)
    raise ValueError("原矿量与精矿量的比值未精确命中附录C表点，请使用已有依据的核定可比能耗。")


def _urea_equivalent(rows):
    return sum(amount if concentration >= 46 else amount * concentration / 46
               for amount, concentration in rows)


def _grade_equivalent(grade, rows):
    return sum(amount if assay == grade else amount * assay / grade for amount, assay in rows)


def _liquid_fuel_equivalent(rows):
    return sum(amount * heat for amount, heat in rows) / Decimal(41868)


_STEEL_FEEDS = {
    "rare_earth": "稀土矿用量",
    "vanadium_titanium": "钒钛磁铁矿用量",
    "laterite_nickel": "红土镍矿用量",
}


def _steel(row_key, key):
    if key in _STEEL_FEEDS:
        label = {"sintering": "烧结原料总量", "pellets": "球团原料总量", "blast": "高炉入炉原料总量"}.get(row_key)
        if label:
            return _ratio((_STEEL_FEEDS[key], "t"), (label, "t"), "%", percent=True,
                          instructions="各类矿料使用同一统计期、工序及原料总量。")
    if row_key.startswith("arc-") and key == "hot_metal":
        return _ratio(("入炉铁水量", "t"), ("电弧炉同期入炉金属料总量", "t"), "%", percent=True)
    if row_key == "converter" and key == "scrap":
        return _ratio(("入炉废钢量", "t"), ("转炉同期入炉金属料总量", "t"), "%", percent=True,
                      instructions="按同口径计量。非零废钢比涉及 ECQ-STD-GB21256-001，当前不能据此判级。")
    return None


def _glass(row_key, key):
    if not row_key.startswith("auto-flat-"):
        return None
    if key == "vehicle_share":
        return _ratio(("用于制造汽车玻璃的原片合格产量", "重量箱"),
                      ("本线同期全部合格产量", "重量箱"), "%", percent=True)
    if key == "capacity_use":
        return _ratio(("本线年合格产量", "重量箱"), ("本线同年适用产能", "重量箱"), "%", percent=True)
    return None


def _fertilizer(row_key, key):
    if row_key.startswith("ammonia-"):
        if key == "nitrogen":
            return _fold("各批最终含氮化肥实物量", "对应实测含氮质量分数", unit="折纯氮t",
                         instructions="含氮率采用与实物量相同的质量基准。采用干基分析时先按实测水分换算。")
        if key == "aqueous":
            return _fold("各批回收氨水实物量", "对应实测含氨质量分数", unit="折纯氨t")
        if key == "methanol_equivalent":
            return _fold("联产粗甲醇实物量", "对应甲醇实测质量分数")
    if row_key.startswith(("map-", "dap-")) and key == "output":
        return _fold("各批符合规定的产品实物量", "对应实测五氧化二磷质量分数")
    if row_key.startswith("urea-") and key == "agreed":
        return BasicRecipe(
            "special_sum", (BasicInput("符合规定的合同及自用产品实物量", "t"),
                             BasicInput("对应实测含氮质量分数", "%", maximum="100")),
            "t", "含氮不足46%的批次按等氮量折至46%；其他符合规定的批次按实物量计。",
            calculator=_urea_equivalent, formula="各批实物产量×适用含氮量÷46%，再累计",
        )
    return None


def _power(standard_id, key):
    if key == "heat_ratio":
        coal = standard_id == "gb-21258-2024"
        heat = "机组经汽轮机向外供应的热量" if coal else "机组供热量"
        total = "汽轮机组总耗热量" if coal else "联合循环总耗热量"
        return _ratio((f"同期{heat}", "GJ"), (f"同期{total}", "GJ"), "%",
                      percent=True, instructions="两项热量须与统计期及对应机组一致。")
    if standard_id == "gb-45247-2025" and key == "carbon_hydrogen":
        return _ratio(("同批燃料的碳质量", "kg"), ("同批燃料的氢质量", "kg"), "")
    if key == "load" and standard_id == "gb-21258-2024":
        return _ratio(("统计期机组利用小时数", "h"), ("统计期机组运行小时数", "h"), "%", percent=True)
    return None


def _weighted_assay(label, denominator, *, allow_above_100=False):
    return BasicRecipe(
        "weighted_mean",
        (BasicInput(label, "%", maximum=None if allow_above_100 else "100"),
         BasicInput(denominator, "t")),
        "%",
    )


def _chemistry(row_key, key):
    if row_key in _CAUSTIC_MINIMUM:
        if key == "concentration":
            return _weighted_assay("本规格该批实测氢氧化钠质量分数", "本规格该批合格烧碱实物产量")
        if key == "total_output":
            return _fold("各规格各批合格烧碱实物产量", "对应实测氢氧化钠质量分数",
                         instructions="汇总报告期全部规格，包含当前评价规格。")
    if row_key in _PVC and key == "total_output":
        return BasicRecipe("sum", (BasicInput("该型合格聚氯乙烯树脂产量", "t"),), "t",
                           "按通用型、糊用型分别填报，包含当前评价类型。")
    return None


def port(row_key, key):
    if row_key == "bulk-share" and key == "share":
        return _ratio(("同期卸船量", "万吨"), ("同期总吞吐量", "万吨"), "%",
                      percent=True, reference="output", fallback=False)


def tungsten_molybdenum(row_key, key):
    if key == "concentration_ratio" and _concentrate_factors(row_key):
        return BasicRecipe(
            "special", (BasicInput("同期原矿处理量", "t", allow_zero=False),
                        BasicInput("同流程精矿实物量", "t", allow_zero=False)),
            "", "采用附录C精确表点。精矿实物量与能耗分母的折标准品位产量分别计量。",
            calculator=partial(_concentrate_ratio, row_key), formula="原矿处理量÷同流程精矿实物量，精确匹配附录C",
        )
    if key == "output":
        factor = "65" if row_key.endswith("-tungsten") else "48" if row_key.startswith("roast-") else "45"
        component = "三氧化钨" if factor == "65" else "钼"
        return BasicRecipe(
            "special_sum", (BasicInput("各批合格精矿实物量", "t"),
                             BasicInput(f"对应实测{component}质量分数", "%", maximum="100")),
            "t", f"按6.1.4.2以{factor}%标准品位折算。",
            calculator=partial(_grade_equivalent, Decimal(factor)),
            formula=f"各批合格精矿实物量×实测品位÷标准品位{factor}%，再累计",
        )


def sulfuric_acid(row_key, key):
    if key == "pure":
        return _weighted_assay("该批硫酸折100%当量比例（发烟硫酸可高于100）", "该批合格硫酸实物量",
                               allow_above_100=True)


def yellow_phosphorus(row_key, key):
    if key in {"p2o5", "fe2o3", "co2"}:
        material = {"p2o5": "五氧化二磷", "fe2o3": "三氧化二铁", "co2": "二氧化碳"}[key]
        return _weighted_assay(f"该批配合炉料实测{material}质量分数", "该批配合炉料量")


def acetic_acid(row_key, key):
    if row_key == "acetic-acid" and key == "acetic_equivalent":
        return _fold("各批合格冰醋酸实物量", "对应实测醋酸质量分数")


def soda_ash(row_key, key):
    if key == "to_heavy":
        return _fold("各批用于生产重质纯碱的轻碱或自产碱液实物量", "对应折轻质纯碱当量比例",
                     instructions="按6.3式（2）累计。已按标准计量的轻质纯碱填100%，自产碱液填核定的实物折算比例。")


def zinc(row_key, key):
    if key == "output" and row_key in {
        "zinc-secondary-oxide", "zinc-secondary-roasted", "zinc-enriched-oxide-roasted"
    }:
        return _fold("各批合格富集氧化锌或焙砂实物量", "对应实测锌质量分数")


def germanium(row_key, key):
    if key == "output" and row_key.startswith("germanium-"):
        return BasicRecipe(
            "sum_products", (BasicInput("各批合格产品实物量", "kg"),
                             BasicInput("对应实测锗质量分数", "%", maximum="100", scale="0.01")),
            "kg",
        )


def coal_mining(row_key, key):
    if row_key == "underground" and key == "mechanization":
        return _ratio(("可以机械化采煤方式采出的原煤量", "t"), ("同期原煤总量", "t"), "%",
                      percent=True, reference="output", fallback=False)


def sandstone(row_key, key):
    if key == "hard_material_percent":
        return _ratio(("需破碎硬质原料量", "t"), ("同期原料总量", "t"), "%", percent=True)


def aluminium(row_key, key):
    if row_key == "liquid-ac" and key in {"dc_total", "start_voltage"}:
        label = "电解系列直流电压" if key == "dc_total" else "每台槽适用焙烧启动电压"
        return BasicRecipe(
            "sum_products", (BasicInput(f"该段{label}", "V"), BasicInput("对应计量时长", "d")),
            "V·d" if key == "dc_total" else "V·d/台",
            "按相同统计口径分段填报计量电压和持续天数，时间段不得重叠。",
        )


def siloxane(row_key, key):
    if key in {"silicon_rate", "chloromethane_rate"}:
        material = "硅粉" if key == "silicon_rate" else "氯甲烷"
        return _ratio((f"本企业当期生产{material}的综合能耗", "kgce"),
                      (f"本企业当期合格{material}产量", "t"), "kgce/t",
                      instructions="按当期监测值核算；无监测条件时采用原字段的标准参考值路径。")


def iron_ore(row_key, key):
    if key == "distance":
        return BasicRecipe(
            "weighted_mean", (BasicInput("分路实测运输距离", "km"),
                              BasicInput("该路同期矿岩运输量", "t")),
            "km", "按同一采区、同一运输方式和同一统计期的矿岩运输量加权。",
        )


def sugar(row_key, key):
    if key == "output":
        return _fold("各品种、等级的合格产品实物产量", "依据GB/T 9289核定的等折一级白砂糖系数",
                     percent=False, instructions="按品种及等级分行。系数以核定的 GB/T 9289 换算依据为准。")


def concrete_products(row_key, key):
    if key == "output":
        return BasicRecipe(
            "sum_products", (BasicInput("该批合格产品实物量（与系数分母同单位）"),
                             BasicInput("按本品种口径核定的体积换算系数")),
            "m³", "同品种按适用依据折算合格体积；本处用于累计已有依据的实物量与系数。",
        )


def coal_liquefaction(row_key, key):
    if row_key in {"direct-liquefaction", "indirect-liquefaction"} and key == "output":
        return BasicRecipe(
            "special_sum", (BasicInput("本工艺适用的液化产品实物量", "t"),
                             BasicInput("按产品实测或有效依据核定的收到基低位发热量", "MJ/t")),
            "toe", "仅填本工艺在6.2.1规定的六类产品。热值按6.2.3取值，41 868 MJ折1吨标准油。",
            calculator=_liquid_fuel_equivalent, formula="各产品实物量×对应低位发热量之和÷41 868 MJ/toe",
        )


def _allocation_recipe(system, basis, fields, *, basis_unit=""):
    recipe = _allocation(system, basis, basis_unit=basis_unit)

    def lookup(_row, key):
        if key.rsplit(".", 1)[-1] in fields:
            return recipe

    return lookup


def ferrosilicon(row, key):
    if row.startswith("ferrosilicon-") and key == "composition":
        return BasicRecipe(
            "weighted_mean",
            (BasicInput("该批实际硅含量", "%", maximum="100", allow_zero=False),
             BasicInput("该批合格实物产量", "t", allow_zero=False)),
            "%", "每批填写经确认的实际硅含量和产量。牌号不能代替实测含量。各批产量合计应与报告期合格实物产量一致。",
        )
    return None


_SPECIAL_RECIPES = {
    ("gb-21341-2022", "detail"): ferrosilicon,
    ("gb-25324-2022", "detail"): _allocation_recipe(
        "辅助附属部门分摊范围内的用能折标量", "能源折标量", ("auxiliary",), basis_unit="kgce",
    ),
    ("gb-21350-2023", "detail"): _allocation_recipe(
        "对应公共系统能源折标量", "经产量和生产难易程度折算的分摊基数", ("auxiliary", "subsidiary"),
    ),
    ("gb-21351-2023", "detail"): _allocation_recipe(
        "对应公共系统能源折标量", "按适用工序核定的分摊基数", ("auxiliary", "subsidiary"),
    ),
    ("gb-30530-2024", "detail"): siloxane,
    ("gb-31335-2024", "detail"): iron_ore,
    ("gb-32044-2015", "detail"): sugar,
    ("gb-38263-2019", "detail"): concrete_products,
    ("gb-30180-2024", "detail"): coal_liquefaction,
    ("gb-29140-2024", "detail"): soda_ash,
    ("gb-25323-2023", "detail"): zinc,
    ("gb-29447-2022", "detail"): germanium,
    ("gb-29447-2026", "detail"): germanium,
    ("gb-29445-2025", "detail"): coal_mining,
    ("gb-30526-2019", "detail"): sandstone,
    ("gb-21346-2022", "detail"): aluminium,
    ("gb-31823-2021", "detail"): port,
    ("gb-29145-2023", "detail"): tungsten_molybdenum,
    ("gb-29141-2012", "detail"): sulfuric_acid,
    ("gb-21345-2024", "detail"): yellow_phosphorus,
    ("gb-29141-2024", "detail"): acetic_acid,
    ("gb-21256-2025", "context"): _steel,
    ("gb-21340-2019", "context"): _glass,
    ("gb-21258-2024", "context"): lambda _row, key: _power("gb-21258-2024", key),
    ("gb-45247-2025", "context"): lambda _row, key: _power("gb-45247-2025", key),
    ("gb-21257-2024", "detail"): _chemistry,
    ("gb-21344-2023", "detail"): _fertilizer,
    ("gb-32032-2024", "detail"): lambda row, key: gold_factors(row) if key == "factor_sum" else None,
    ("gb-30251-2024", "detail"): lambda row, key: (
        REFINERY_UNITS if (row, key) == ("refinery", "weighted_units") else None
    ),
}


def special_recipe(standard_id, row_key, kind, key):
    """仍使用原标准的指标入口，返回对应参数的基础量录入定义。"""
    provider = _SPECIAL_RECIPES.get((standard_id, kind))
    return provider(row_key, key) if provider else None
