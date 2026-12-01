"""试算能源小计的单位按标准版本和工况登记。"""

from .nx15.power_metals import COAL_POWER, GAS_POWER, is_condensing_power


def _units(**groups):
    return {key: unit for unit, keys in groups.items() for key in keys.split()}


# 分工序录入的字段使用含工序序号的完整字段名。
ENERGY_SUBTOTAL_UNITS = {
    "gb-21252-2023": _units(kJ="fuel_heat purchased_heat"),
    "gb-21256-2025": _units(kgce="gross recovered"),
    "gb-21257-2024": _units(kgce="conversion downstream_net energy_in energy_out upstream_net"),
    "gb-21258-2024": _units(),
    "gb-21340-2019": _units(kgce="electricity_ce fuel main_fuel other_energy"),
    "gb-21341-2022": _units(kgce="carbon power recovery smelt"),
    "gb-21343-2023": _units(kgce="energy_in energy_out"),
    "gb-21344-2023": _units(kgce="energy export joint_coal joint_power"),
    "gb-21345-2024": _units(kgce="export other"),
    "gb-21346-2022": _units(kgce="additional gross"),
    "gb-21347-2023": _units(kgce="auxiliary export main subsidiary"),
    "gb-21350-2023": _units(kgce="gross recovered"),
    "gb-21351-2023": _units(kgce="0.export 0.heating 0.main 1.export 1.heating 1.main 2.export 2.heating 2.main export heating main"),
    "gb-21370-2017": _units(kgce="net shared"),
    "gb-25323-2023": _units(kgce="energy"),
    "gb-25324-2022": _units(kgce="0.heat 0.main 1.heat 1.main 2.heat 2.main 3.main"),
    "gb-29140-2024": _units(kgce="energy_in energy_out"),
    "gb-29141-2012": _units(kgce="energy export"),
    "gb-29141-2024": _units(kgce="energy export"),
    "gb-29145-2023": _units(kgce="energy export"),
    "gb-29435-2012": _units(tce="energy"),
    "gb-29435-2025": _units(tce="export"),
    "gb-29436-2023": _units(kgce="energy_in energy_out"),
    "gb-29438-2012": _units(kgce="energy_in energy_out"),
    "gb-29445-2025": _units(kgce="net"),
    "gb-29447-2022": _units(kgce="energy sold_energy"),
    "gb-29447-2026": _units(kgce="energy sold_energy"),
    "gb-29448-2022": _units(kgce="energy export"),
    "gb-29449-2024": _units(kgce="energy_in energy_out feedstock tail_gas"),
    "gb-29450-2012": _units(tce="energy export"),
    "gb-29995-2024": _units(kgce="net"),
    "gb-30180-2024": _units(kgce="energy_in energy_out recovery"),
    "gb-30182-2013": _units(kJ="coal_heat gas_heat oil_heat"),
    "gb-30183-2013": {},
    "gb-30184-2013": _units(kJ="fuel_heat"),
    "gb-30185-2025": _units(kgce="energy"),
    "gb-30251-2024": _units(kgce="energy export", kgoe="heat"),
    "gb-30526-2019": _units(kgce="coal electricity gas oil total"),
    "gb-30530-2024": _units(kgce="energy"),
    "gb-31335-2024": _units(kgce="gross recovered roast roast_recovery"),
    "gb-31823-2021": _units(tce="aux handling heating"),
    "gb-31825-2024": _units(MJ="heat", kgce="alkali_recovery energy main_recovery waste_recovery"),
    "gb-31830-2024": _units(kgce="auxiliary energy export"),
    "gb-32032-2024": _units(kgce="energy"),
    "gb-32044-2015": _units(kgce="energy export"),
    "gb-32047-2025": _units(kgce="energy export"),
    "gb-32051-2024": _units(kgce="energy export waste_acid"),
    "gb-33654-2017": _units(kJ="heat"),
    "gb-36887-2018": _units(kgce="energy"),
    "gb-36888-2018": {},
    "gb-36889-2025": _units(kgce="energy"),
    "gb-36890-2018": _units(kgce="energy"),
    "gb-36891-2018": _units(kgce="other_energy"),
    "gb-36892-2018": _units(kgce="other_energy"),
    "gb-38263-2019": {},
    "gb-40877-2021": _units(kgce="energy"),
    "gb-40878-2021": _units(kgce="energy"),
    "gb-45246-2025": _units(kgce="back_energy energy front_energy"),
    "gb-45247-2025": _units(),
    "gb-45549-2025": _units(kgce="energy"),
    "gb-46029-2025": _units(kgce="energy export"),
    "gb-47835-2026": _units(kgce="energy"),
}

_REFINERY_OIL_EQUIVALENT = {
    "refinery", "ethylene", "polypropylene-gas", "polypropylene-liquid", "styrene-ethylene",
    "styrene-dry-gas", "styrene-cooxidation", "p-xylene",
}
_ENERGY_UNIT_BY_ROW = {
    "gb-30183-2013": {
        (f"comparable-coke--{criterion}", "total"): "kgce"
        for criterion in ("existing", "admission", "advanced")
    },
    "gb-36888-2018": {("transport", "total"): "kgce"},
    "gb-30251-2024": {
        (row, key): "kgoe" for row in _REFINERY_OIL_EQUIVALENT for key in ("energy", "export")
        if (row, key) != ("refinery", "export")
    },
}


def energy_subtotal_unit(standard_id, row_key, field_key):
    if standard_id in (COAL_POWER, GAS_POWER) and field_key == "allocated_coal":
        return "kgce" if is_condensing_power(row_key) else None
    unit = _ENERGY_UNIT_BY_ROW.get(standard_id, {}).get((row_key, field_key))
    if unit is not None:
        return unit
    return ENERGY_SUBTOTAL_UNITS.get(standard_id, {}).get(field_key)
