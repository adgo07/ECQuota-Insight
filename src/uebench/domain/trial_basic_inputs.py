"""各版试算已有能量小计的基础量入口。字段、计量边界及目标单位来自标准适配器。"""
from .models import parse_decimal
from .basic_parameters import BasicInput, BasicRecipe, EnergyFactor, describe_basic_rows, evaluate_basic_recipe, is_blank
from .industry_basic_recipes import special_recipe
from .industry_energy_units import energy_subtotal_unit
from .nx15.power_metals import COAL_POWER, GAS_POWER, is_condensing_power


_NET = {
    ("gb-21257-2024", "upstream_net"), ("gb-21257-2024", "downstream_net"),
    ("gb-21370-2017", "net"), ("gb-21370-2017", "shared"),
    ("gb-25323-2023", "energy"), ("gb-29435-2012", "energy"),
    ("gb-29995-2024", "net"), ("gb-30251-2024", "heat"),
    ("gb-30530-2024", "energy"), ("gb-32032-2024", "energy"),
}

_POWER_SHARE = ("kgce", "按适用电热分摊条款核定当前供电或供热指标的份额")
_VERIFIED_ONLY = {
    "gb-21344-2023": {
        "allocated": ("kWh", "按适用统计口径核定分摊给碳酸氢铵的辅助及附属系统电耗"),
    },
    "gb-21345-2024": {
        "carbon": ("kgce", "按有效依据核定式（3）的炭质还原剂综合能耗 EPT（ECQ-STD-GB21345-001）"),
        "allocated": ("kgce", "按 §6.2.2.6 核定分摊给本产品的能耗及损失"),
        "acid": ("t", "按有效依据核定式（9）的折合量（ECQ-STD-GB21345-002）"),
        "chemicals": ("t", "按有效依据核定式（10）的折合量（ECQ-STD-GB21345-002）"),
        "imported_mud": ("t", "按有效依据核定式（8）的扣除量（ECQ-STD-GB21345-002）"),
    },
    "gb-29435-2012": {
        "allocated": ("tce", "按 §5.1 核定分摊给本产品的间接综合能耗及损耗"),
    },
    "gb-29435-2025": {
        "energy": ("tce", "分别计量时录入本产品三系统折标总量；共线不能分计时须按 §6.1 稀土元素含量分摊"),
    },
    "gb-29447-2026": {
        "purchased_energy": ("kgce", "按 §6.3.3 核定外购原辅材料及中间产品折标量"),
    },
    "gb-30183-2013": {
        (f"comparable-energy--{criterion}", "total"): (
            "kgce", "按标准核定综合能耗总量并保留一位小数（ECQ-STD-GB30183-001）",
        )
        for criterion in ("existing", "admission", "advanced")
    },
    "gb-36888-2018": {
        ("production", "total"): ("kgce", "按标准核定生产折标总量并保留两位小数（ECQ-STD-GB36888-001）"),
    },
    "gb-38263-2019": {
        "total": ("kgce", "核定综合能耗总量，寒冷地区须先完成适用冬期煤耗修正（ECQ-STD-GB38263-001）"),
    },
}

_ENERGY_NOTES = {
    ("gb-29435-2025", "export"): "仅填外供或非生产用途回收能量，生产内部回用不重复计入。",
    ("gb-29447-2022", "sold_energy"): "外售量乘适用的实际单位耗能，逐项填报。",
    ("gb-29447-2026", "sold_energy"): "外售量乘适用的实际单位耗能，逐项填报。",
    ("gb-36888-2018", "total"): "采用实测或有有效依据的折标系数。附录A争议系数需先核实。",
}


def verified_input(sid, row_key, kind, key):
    if kind == "detail":
        if sid in (COAL_POWER, GAS_POWER) and key == "allocated_coal" and not is_condensing_power(row_key):
            return _POWER_SHARE
        fields = _VERIFIED_ONLY.get(sid, {})
        return fields.get((row_key, key), fields.get(key))
    return None


def basic_recipe(sid, row_key, kind, key, label):
    if verified_input(sid, row_key, kind, key):
        return None
    special = special_recipe(sid, row_key, kind, key)
    if special is not None:
        return special
    field = key.rsplit(".", 1)[-1]
    if kind != "detail":
        return None
    unit = energy_subtotal_unit(sid, row_key, key)
    if unit is None:
        return None
    factors = ()
    instructions = f"仅汇总本项统计边界内的数据：{label}。"
    instructions += _ENERGY_NOTES.get((sid, key), "")
    if sid == "gb-21341-2022" and field in {"smelt", "power"}:
        factors = (EnergyFactor("电力（当量），无实测条件时选用", "kWh", "0.1229",
                                "GB 21341—2022 §6.1.2、资料性附录A表A.1"),)
        instructions += "各能源优先用统计期实测数据。"
    return BasicRecipe("energy", (), unit, instructions, energy_factors=factors,
                       allow_deductions=(sid, field) in _NET)


def reference_kinds(kind):
    return kind, "detail" if kind == "context" else "context"


def derive_entry(sid, row_key, entry, fields):
    """在业务入口重算基础量；编辑器显示值不能覆盖原始计量推导的结果。"""
    sources = entry.get("basic_inputs", {})
    if not isinstance(sources, dict) or sources.keys() - {"detail", "context"}:
        raise ValueError("基础量的录入位置无效")
    derived = dict(entry)
    trace = {}
    pending = {}
    for kind, records in sources.items():
        dest = "detail" if kind == "detail" else "conditions"
        if not isinstance(records, dict) or (kind == "detail" and entry.get("detail") is None):
            raise ValueError("基础量应填写在当前启用的明细或工况字段")
        derived[dest] = dict(entry.get(dest, {}))
        for key, rows in records.items():
            label = fields[kind].get(key)
            verified = verified_input(sid, row_key, kind, key) if label else None
            if verified:
                raise ValueError(f"{label}仅接受核定值。{verified[1]}。")
            recipe = basic_recipe(sid, row_key, kind, key, label) if label else None
            if recipe is None or not isinstance(rows, list):
                raise ValueError(f"所选工况不支持该基础量：{label or key}")
            pending[kind, key] = (dest, label, recipe, rows)

    active = set()
    finished = set()

    def resolve(target):
        kind, key = target
        dest, label, recipe, rows = pending[target]
        if target in active:
            raise ValueError(f"{label}的关联基础量相互引用")
        if target not in finished:
            active.add(target)

            def reference(name):
                for group in reference_kinds(kind):
                    record = derived.get("detail" if group == "detail" else "conditions") or {}
                    if (group, name) in pending:
                        return resolve((group, name))
                    if not is_blank(value := record.get(name)):
                        return value
                return None

            value = evaluate_basic_recipe(recipe, rows, source_value=reference)
            derived[dest][key] = str(value)
            trace[label + " · 基础量"] = "；".join(describe_basic_rows(recipe, rows, source_value=reference))
            active.remove(target)
            finished.add(target)
        return derived[dest][key]

    for target in pending:
        resolve(target)
    if sid == "gb-21341-2022" and row_key.startswith("ferrosilicon-") and ("detail", "composition") in pending:
        rows = pending["detail", "composition"][3]
        total = evaluate_basic_recipe(BasicRecipe("sum", (BasicInput("该批合格实物产量", "t"),), "t"),
                                      [[mass] for _, mass in rows])
        output = derived["detail"].get("output")
        if not is_blank(output) and parse_decimal(output, field_name="报告期合格实物产量") != total:
            raise ValueError(f"各批产量合计为 {total} t，请核对报告期合格实物产量")
        derived["detail"]["output"] = str(total)
    return derived, trace
