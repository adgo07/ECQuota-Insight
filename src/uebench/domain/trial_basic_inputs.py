"""各版试算已有能量小计的基础量入口。字段、计量边界及目标单位来自标准适配器。"""
import re

from .basic_parameters import BasicRecipe, EnergyFactor, describe_basic_rows, evaluate_basic_recipe, is_blank
from .industry_basic_recipes import special_recipe


# 仅给列明的小计提供逐项实耗录入。功率、热值、单位指标及折标系数本身不可视作能源总量。
_FIELDS = {
    "21252-2023": "fuel_heat purchased_heat",
    "21256-2025": "gross recovered",
    "21257-2024": "upstream_net downstream_net energy_in energy_out conversion",
    "21258-2024": "allocated_coal",
    "21340-2019": "main_fuel other_energy fuel electricity_ce",
    "21341-2022": "smelt carbon power recovery",
    "21343-2023": "energy_in energy_out",
    "21344-2023": "energy export joint_coal joint_power",
    "21345-2024": "carbon other allocated export",
    "21346-2022": "gross additional",
    "21347-2023": "main auxiliary subsidiary export",
    "21350-2023": "gross auxiliary subsidiary recovered",
    "21351-2023": "main auxiliary subsidiary export heating",
    "21370-2017": "net shared",
    "25323-2023": "energy",
    "25324-2022": "main auxiliary heat",
    "29140-2024": "energy_in energy_out",
    "29141-2012": "energy export",
    "29141-2024": "energy export",
    "29145-2023": "energy export",
    "29435-2012": "energy allocated",
    "29435-2025": "energy export",
    "29436-2023": "energy_in energy_out",
    "29438-2012": "energy_in energy_out",
    "29445-2025": "net",
    "29447-2022": "energy sold_energy",
    "29447-2026": "energy purchased_energy sold_energy",
    "29448-2022": "energy export",
    "29449-2024": "energy_in energy_out feedstock tail_gas",
    "29450-2012": "energy export",
    "29995-2024": "net",
    "30180-2024": "energy_in energy_out recovery",
    "30182-2013": "coal_heat oil_heat gas_heat",
    "30183-2013": "total",
    "30184-2013": "fuel_heat",
    "30185-2025": "energy",
    "30251-2024": "energy heat export",
    "30526-2019": "coal electricity gas oil total",
    "30530-2024": "energy",
    "31335-2024": "gross recovered roast roast_recovery",
    "31823-2021": "handling aux heating",
    "31825-2024": "heat energy main_recovery waste_recovery alkali_recovery",
    "31830-2024": "energy auxiliary export",
    "32032-2024": "energy",
    "32044-2015": "energy export",
    "32047-2025": "energy export",
    "32051-2024": "energy export waste_acid",
    "33654-2017": "heat",
    "36887-2018": "energy",
    "36888-2018": "total",
    "36889-2025": "energy",
    "36890-2018": "energy",
    "36891-2018": "other_energy",
    "36892-2018": "other_energy",
    "38263-2019": "total",
    "40877-2021": "energy",
    "40878-2021": "energy",
    "45246-2025": "energy front_energy back_energy",
    "45247-2025": "allocated_coal",
    "45549-2025": "energy",
    "46029-2025": "energy export",
    "47835-2026": "energy",
}
_ENERGY_FIELDS = {"gb-" + sid: frozenset(keys.split()) for sid, keys in _FIELDS.items()}
_UNIT = re.compile(r"[（(](kgce|tce|kgoe|kJ|MJ|GJ)(?=[）)，,])")
_NET = {
    ("gb-21257-2024", "upstream_net"), ("gb-21257-2024", "downstream_net"),
    ("gb-21370-2017", "net"), ("gb-21370-2017", "shared"),
    ("gb-25323-2023", "energy"), ("gb-29435-2012", "energy"),
    ("gb-29995-2024", "net"), ("gb-30251-2024", "heat"),
    ("gb-30530-2024", "energy"), ("gb-32032-2024", "energy"),
}


def basic_recipe(sid, row_key, kind, key, label):
    special = special_recipe(sid, row_key, kind, key)
    if special is not None:
        return special
    field = key.rsplit(".", 1)[-1]
    if kind != "detail" or field not in _ENERGY_FIELDS.get(sid, ()):
        return None
    unit = _UNIT.search(label)
    if unit is None:
        return None  # 同一字段名在其他工艺可能表示不同量纲。
    factors = ()
    instructions = f"仅汇总本项统计边界内的数据：{label}。"
    if sid == "gb-21341-2022" and field in {"smelt", "power"}:
        factors = (EnergyFactor("电力（当量），无实测条件时选用", "kWh", "0.1229",
                                "GB 21341—2022 §6.1.2、资料性附录A表A.1"),)
        instructions += "各能源优先用统计期实测数据。"
    return BasicRecipe("energy", (), unit[1], instructions, energy_factors=factors,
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
    return derived, trace
