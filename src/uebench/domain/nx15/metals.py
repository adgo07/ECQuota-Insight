"""有色金属与炭素标准的明细试算，输入采用各条款的统计口径。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1


@dataclass(frozen=True)
class _Formula:
    fields: tuple[tuple[str, str], ...]
    complete: Callable[[dict[str, Decimal]], Decimal]


def _ratio(numerator: Decimal, tonnes: Decimal) -> Decimal:
    if tonnes <= 0:
        raise ValueError("计算分母必须大于零")
    return numerator / tonnes


def _percent(value: Decimal) -> Decimal:
    if value > 100:
        raise ValueError("含水量不能超过100%")
    return value / 100


def _ratio_formula(numerator, label, mass_label="合格产量（t）"):
    return _Formula(((numerator, label), ("output", mass_label)),
                    lambda v: _ratio(v[numerator], v["output"]))


def _liquid_ac(values):
    if values["start_voltage"] > 30:
        raise ValueError("每台槽焙烧启动电压累计不能超过30 V·d/台")
    if values["started_cells"] != values["started_cells"].to_integral_value():
        raise ValueError("焙烧启动槽数必须为整数")
    amounts = (
        ("stopped_days", "stopped_voltage"),
        ("started_cells", "start_voltage"),
        ("running_days", "external_voltage"),
        ("running_days", "corridor_voltage"),
    )
    losses = sum(values["metered"] * _ratio(values[count] * values[voltage], values["dc_total"])
                 for count, voltage in amounts)
    return _ratio(values["metered"] - losses, values["output"])


def _alumina(comprehensive):
    fields = (
        ("gross", "工艺能源消耗折标合计（kgce）"),
        ("condensate", "蒸发及溶出蒸汽冷凝回水量（t）"),
        ("condensate_factor", "蒸汽冷凝回水折标系数（kgce/t）"),
        ("output", "合格冶金级氧化铝产量（t）"),
    )
    if comprehensive:
        fields += (("additional", "统计范围内其余辅助及附属系统折标能耗（kgce）"),)

    def complete(values):
        tonnes = values["output"]
        process = (_ratio(values["gross"], tonnes)
                   - _ratio(values["condensate"], tonnes) * values["condensate_factor"])
        if process < 0:
            raise ValueError("扣除冷凝回水后工艺能耗不能为负数")
        return process + _ratio(values.get("additional", Decimal(0)), tonnes)

    return _Formula(fields, complete)


_ELECTROLYTIC = {
    "liquid-ac": _Formula((
        ("metered", "整流机组输入侧计量的工艺交流电量（kW·h）"),
        ("output", "正常生产的合格电解铝液产量（t）"),
        ("dc_total", "电解系列直流电压累计（V·d）"),
        ("stopped_days", "停槽累计天数（d）"),
        ("stopped_voltage", "停槽导电母线及短路口电压降（V）"),
        ("started_cells", "焙烧启动槽数（台）"),
        ("start_voltage", "每台槽焙烧启动电压累计（V·d/台）"),
        ("running_days", "运行日数（d）"),
        ("external_voltage", "外补偿及导电母线电压降（V）"),
        ("corridor_voltage", "各段通廊母线电压降（V）"),
    ), _liquid_ac),
    "liquid-comprehensive-ac": _Formula((
        ("metered", "铝液范围交流电量及线路损失（kW·h）"),
        ("desulfurization", "系列烟气净化电解脱硫电量（kW·h）"),
        ("output", "正常生产的合格电解铝液产量（t）"),
    ), lambda v: _ratio(v["metered"] - v["desulfurization"], v["output"])),
    "ingot-comprehensive-ac": _Formula((
        ("liquid", "铝锭使用铝液对应的净综合交流电量（kW·h）"),
        ("casting", "铸造及其辅助附属系统用电（kW·h）"),
        ("output", "合格交库铝锭产量，含自用量（t）"),
    ), lambda v: _ratio(v["liquid"] + v["casting"], v["output"])),
    "ingot-comprehensive-energy": _ratio_formula(
        "gross", "铝锭范围各能源折标净合计（kgce）", "合格交库铝锭产量，含自用量（t）"
    ),
    "bayer-process": _alumina(False),
    "bayer-comprehensive": _alumina(True),
    "other-process": _alumina(False),
    "other-comprehensive": _alumina(True),
}


def _silicon_magnesium(is_silicon):
    fields = (
        ("main", "主要生产系统能源折标合计（kgce）"),
        ("auxiliary", "辅助生产系统能耗，已按标准扣除排除项（kgce）"),
        ("subsidiary", "附属生产系统能耗（kgce）"),
        ("export", "回收并外供二次能源折标量（kgce）"),
        ("output", "合格入库工业硅（t）" if is_silicon else "合格入库原生镁锭（t）"),
    )
    if is_silicon:
        fields += (("reductant", "所选主还原剂用量（t）"), ("total_reductant", "全部还原剂用量（t）"))

    def complete(values):
        if is_silicon:
            reductant = values["reductant"]
            total_reductant = values["total_reductant"]
            if total_reductant <= 0:
                raise ValueError("全部还原剂用量必须大于零")
            # 比较同量纲差值，避免先求占比时将临界值舍入到 50% 或 100%。
            if reductant > total_reductant or reductant.fma(2, total_reductant.copy_negate()) <= 0:
                raise ValueError("所选主还原剂占比必须大于50%且不超过100%")
        return _ratio(values["main"] + values["auxiliary"] + values["subsidiary"] - values["export"], values["output"])

    return _Formula(fields, complete)


def _graphitizing_energy(values):
    if values["output"] > values["all_output"]:
        raise ValueError("评价品种合格产量不能超过石墨化工序总合格产量")
    if values["electricity"] > 0 and values["electricity_factor"] <= 0:
        raise ValueError("有计量工艺电耗时，折标系数必须大于零")
    shared = _ratio(values["shared"], values["all_output"])
    separate = _ratio(values["electricity"] * values["electricity_factor"], values["output"])
    return shared + separate


_GRAPHITIZING_ENERGY = _Formula((
    ("shared", "石墨化公共净能耗，排除各品种单列工艺电量（kgce）"),
    ("all_output", "石墨化工序全部适用电极品种总合格产量（t）"),
    ("output", "评价品种石墨化合格产量（t）"),
    ("electricity", "评价品种单独计量的石墨化工艺电量（kW·h）"),
    ("electricity_factor", "工艺电量折标系数（kgce/kW·h）"),
), _graphitizing_energy)


def _aluminum_stage(stage):
    required = (
        ("main", "主要生产系统能源折标合计（kgce）"),
        ("auxiliary", "分摊辅助生产系统能耗（kgce）"),
        ("subsidiary", "分摊附属生产系统能耗（kgce）"),
        ("export", "二次能源回收并外供量（kgce）"),
        ("heating", "已计入上述能耗的冬季采暖，应扣除（kgce）"),
        ("output", "合格产量（t）"),
    )

    def complete(values):
        gross = values["main"] + values["auxiliary"] + values["subsidiary"]
        return _ratio(gross - values["export"] - values["heating"], values["output"])

    return stage, _Formula(required, complete)


def _consumption(terms, deduction, output):
    return _ratio(sum(terms) - deduction, output)


_CARBON_ALUMINUM_STAGES = {
    "calcination": "煅烧",
    "forming": "成型",
    "baking": "焙烧",
    "assembly": "组装",
    "forming-baking-machining": "成型焙烧加工",
    "forming-baking": "成型焙烧",
    "graphitizing-machining": "石墨化加工",
    "mixing": "混捏",
}


def _carbon_aluminum_stage(product, stage):
    base_fields = (
        ("main", "工序能源实耗折标合计，不含单列消耗（kgce）"),
        ("auxiliary", "按条款分摊的辅助附属部门能耗（kgce）"),
        ("output", "工序合格产量（t）"),
    )
    if stage == "calcination":
        resource = "石油焦" if product in ("anode", "graphitized-cathode") else "无烟煤"
        fields = base_fields + (
            ("feed", f"收到基{resource}消耗量（t）"),
            ("moisture", f"{resource}含水量（%）"),
            ("discharged", "排出煅后物料总量（t）"),
            ("factor", f"{resource}折标系数（kgce/kg）"),
            ("heat", "回收余热折标量（kgce）"),
        )

        def complete(values):
            burnoff = values["feed"] * (1 - _percent(values["moisture"])) - values["discharged"]
            if burnoff < 0:
                raise ValueError("煅后排出量不能大于入炉干物料量")
            return _consumption((values["main"], values["auxiliary"], burnoff * 1000 * values["factor"]),
                                values["heat"], values["output"])

        return _Formula(fields, complete)
    if stage in ("baking", "forming-baking", "forming-baking-machining"):
        fields = base_fields + (
            ("charged", "生块装炉量（t）"),
            ("discharged", "焙烧块出炉量（t）"),
            ("tar", "烟气净化系统焦油外排量（t）"),
            ("volatile_factor", "挥发份折标系数（kgce/kg）"),
            ("filler", "收到基填充料补充量（t）"),
            ("filler_moisture", "填充料含水量（%）"),
            ("filler_dust", "天车收尘粉外排量（t）"),
            ("filler_factor", "填充料折标系数（kgce/kg）"),
            ("heat", "焙烧回收余热折标量（kgce）"),
        )

        def complete(values):
            volatile_mass = values["charged"] - values["discharged"] - values["tar"]
            filler_mass = values["filler"] * (1 - _percent(values["filler_moisture"])) - values["filler_dust"]
            if min(volatile_mass, filler_mass) < 0:
                raise ValueError("挥发份燃烧量和填充料烧损量不能为负数")
            return _consumption(
                (values["main"], values["auxiliary"], volatile_mass * 1000 * values["volatile_factor"],
                 filler_mass * 1000 * values["filler_factor"]), values["heat"], values["output"]
            )

        return _Formula(fields, complete)
    return _Formula(base_fields, lambda v: _ratio(v["main"] + v["auxiliary"], v["output"]))


def _stage_sum(stages):
    fields = tuple(
        (f"{index}.{key}", f"{stage} · {label}" if len(stages) > 1 else label)
        for index, (stage, formula) in enumerate(stages)
        for key, label in formula.fields
    )

    def complete(values):
        results = []
        for index, (stage, formula) in enumerate(stages):
            try:
                result = formula.complete({key: values[f"{index}.{key}"] for key, _ in formula.fields})
                if result < 0:
                    raise ValueError("扣减后的净能耗不能为负数")
            except ValueError as exc:
                raise ValueError(f"{stage}：{exc}") from exc
            results.append(result)
        return sum(results, Decimal(0))

    return _Formula(fields, complete)


def _aluminum_formulas(row_key):
    if row_key.startswith("surface-with-substrate."):
        return _stage_sum(tuple(map(_aluminum_stage, ("基材", "表面处理"))))
    if row_key.startswith("composite-with-substrate."):
        return _stage_sum(tuple(map(_aluminum_stage, ("基材", "表面处理", "复合"))))
    return _aluminum_stage("生产工序")[1]


def _find_formula(standard_id, row_key):
    if standard_id == "gb-21346-2022":
        return _ELECTROLYTIC.get(row_key)
    if standard_id == "gb-21347-2023":
        return _silicon_magnesium(row_key.startswith("silicon-"))
    if standard_id == "gb-21351-2023":
        return _aluminum_formulas(row_key)
    if standard_id == "gb-25324-2022":
        product, *stages = row_key.split(".")
        if not stages or any(stage not in _CARBON_ALUMINUM_STAGES for stage in stages):
            return None
        return _stage_sum(tuple((_CARBON_ALUMINUM_STAGES[stage], _carbon_aluminum_stage(product, stage)) for stage in stages))
    if standard_id == "gb-21370-2017":
        if row_key.endswith("-electricity"):
            if row_key.startswith("graphitizing-"):
                return _ratio_formula("electricity", "评价品种单独计量的石墨化工艺电量（kW·h）",
                                      "评价品种石墨化合格产量（t）")
            return _ratio_formula("electricity", "石墨电极产品电耗合计（kW·h）")
        if row_key.startswith("graphitizing-"):
            return _GRAPHITIZING_ENERGY
        if row_key.startswith("baking-"):
            return _ratio_formula("net", "评价品种焙烧工序净能耗，混产按附录B分配（kgce）",
                                  "评价品种焙烧合格产量（t）")
        return _ratio_formula("net", "产品生产过程净能耗折标量（kgce）")
    return None


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    formula = _find_formula(standard_id, row_key)
    return list(formula.fields) if formula else []


def field_rules(standard_id: str, row_key: str, key: str, kind: str) -> dict:
    key = key.rsplit(".", 1)[-1]
    rules = {
        "domain": "positive" if key in {"output", "all_output", "dc_total", "total_reductant"} else "nonnegative",
        "required": True,
    }
    if key in {"moisture", "filler_moisture"}:
        rules["maximum"] = Decimal(100)
    if key == "start_voltage":
        rules["maximum"] = Decimal(30)
    if key == "started_cells":
        rules["integral"] = True
    return rules


def shared_fields(standard_id: str, group: str) -> tuple[str, ...]:
    if standard_id == "gb-21346-2022":
        if group in ("bayer", "other"):
            return ("output", "gross", "condensate", "condensate_factor")
        if group in ("liquid", "ingot"):
            return ("output",)
    if standard_id == "gb-21370-2017":
        if group in ("graphitizing-rp", "graphitizing-hp", "graphitizing-uhp"):
            return ("output", "electricity")
        if group in ("graphite-rp", "graphite-hp", "graphite-uhp"):
            return ("output",)
    return ()


_SHARED_LABELS = {
    "output": "同一产品或工序的合格产量",
    "gross": "氧化铝工艺能源折标量",
    "condensate": "蒸汽冷凝回水量",
    "condensate_factor": "冷凝回水折标系数",
    "electricity": "同一品种的石墨化工艺电量",
}


def validate_group(standard_id: str, entries: dict) -> None:
    if len(entries) < 2:
        return
    first_key = next(iter(entries))
    group = first_key.split("-", 1)[0] if standard_id == "gb-21346-2022" else first_key.removesuffix("-electricity")
    shared = shared_fields(standard_id, group)
    if not shared:
        return

    valid_details = []
    for row_key, entry in entries.items():
        detail = entry.get("detail")
        if detail is None:
            continue
        try:
            calculate(standard_id, row_key, detail)
        except (ValueError, TypeError, DecimalException):
            continue
        valid_details.append(detail)

    for key in shared:
        label = _SHARED_LABELS[key]
        values = {parse_decimal(detail[key], field_name=label) for detail in valid_details}
        if len(values) > 1:
            raise ValueError(f"{label}在各指标明细中必须填写一致")


def calculate(standard_id: str, row_key: str, values: dict[str, str]) -> Decimal:
    formula = _find_formula(standard_id, row_key)
    if formula is None or set(values) != {key for key, _ in formula.fields}:
        raise ValueError("明细计量项不完整")
    with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
        parsed_values = {}
        for key, label in formula.fields:
            number = parse_decimal(values[key], field_name=label)
            if number < 0:
                raise ValueError(f"{label}不能为负数")
            if number == 0 and field_rules(standard_id, row_key, key, "detail")["domain"] == "positive":
                raise ValueError(f"{label}必须大于零")
            parsed_values[key] = number
        result = formula.complete(parsed_values)
        if result < 0:
            raise ValueError("扣除后的单位产品能耗不能为负数")
        return result
