"""焦炭五类能流归集，采用经原文核实的有效系数及实测热值/热焓折标。"""
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from .gb21342 import CokeEnergyInput, CokeCalculationError, LABELS, _optional_number, _declared_context
from .coke_reference import (
    FUEL_IDS as FUEL_IDS,
    REFERENCES as REFERENCES,
    STEAM_IDS as STEAM_IDS,
    verified_flow_reference_payload as verified_flow_reference_payload,
)

FLOW_VERSION = "gb21342-flows-v2"
COMPONENTS = tuple(key for key in LABELS if key != "dry_coke_output_t")


@dataclass(frozen=True)
class CokeFlow:
    flow_id: str
    component: str
    energy_id: str
    quantity: Decimal | str | int | None
    unit: str
    measured_coefficient: Decimal | str | int | None = None
    coefficient_unit: str | None = None
    source: str = ""
    pressure_mpa: Decimal | str | int | None = None
    temperature_c: Decimal | str | int | None = None
    pressure_basis: str = "absolute"
    measured_calorific_value: Decimal | str | int | None = None
    calorific_value_unit: str | None = None
    measured_enthalpy_kj_per_kg: Decimal | str | int | None = None


@dataclass(frozen=True)
class FlowValue:
    flow: CokeFlow
    coefficient: Decimal | None
    coefficient_unit: str | None
    coefficient_source: str
    energy_kgce: Decimal | None
    reason: str = ""
    conversion_trace: dict | None = None


@dataclass(frozen=True)
class CokeFlowResult:
    rows: tuple[FlowValue, ...]
    totals: dict[str, Decimal | None]
    warnings: tuple[str, ...]
    version: str = FLOW_VERSION

    def energy_input(self, dry_coke_output_t, external_services_status):
        missing = [LABELS[k] for k, v in self.totals.items() if v is None]
        if missing:
            raise CokeCalculationError("能流分量待确定：" + "、".join(missing))
        return CokeEnergyInput(**self.totals, dry_coke_output_t=dry_coke_output_t,
                               external_services_status=external_services_status)


def _conversion(unit, base, parameters):
    if unit == base:
        return Decimal(1)
    conversions = {(a, b): c for a, b, c in parameters["unit_conversions"]}
    if (unit, base) not in conversions:
        raise CokeCalculationError(f"数量单位{unit}不能转换为系数分母单位{base}")
    return Decimal(conversions[unit, base])


def find_steam_node(table, pressure, temperature):
    return next((row for row in table if pressure == Decimal(row[0]) and temperature == Decimal(row[1])), None)


def aggregate_flows(flows, *, zero_components=(), flow_parameters=None):
    """未出现的分量为缺失；真实零须显式声明。重复物理流ID直接拒绝。"""
    expected = verified_flow_reference_payload()
    parameters = expected if flow_parameters is None else flow_parameters
    if parameters != expected:
        raise CokeCalculationError("焦炭能流参数与已核实版本不一致")
    flows = tuple(flows)
    zero_components = frozenset(zero_components)
    if not zero_components <= set(COMPONENTS):
        raise CokeCalculationError("零发生量分量无效")
    totals = {key: Decimal(0) if key in zero_components else None for key in COMPONENTS}
    seen, grouped, rows, warnings = set(), {}, [], []
    try:
        with localcontext(_declared_context()):
            for flow in flows:
                if not isinstance(flow, CokeFlow) or not isinstance(flow.flow_id, str) or not flow.flow_id.strip():
                    raise CokeCalculationError("每股能流必须具有非空的唯一标识")
                if flow.flow_id in seen:
                    raise CokeCalculationError("同一股能流重复计入，请核查回收与抵扣")
                seen.add(flow.flow_id)
                if flow.component not in COMPONENTS or flow.component in zero_components:
                    raise CokeCalculationError("能流分量无效，或明细与零发生量声明冲突")
                quantity = _optional_number(flow.quantity, "能流数量")
                measured = _optional_number(flow.measured_coefficient, "实测有效折标系数")
                q = _optional_number(flow.measured_calorific_value, "实测收到基低位热值")
                h = _optional_number(flow.measured_enthalpy_kj_per_kg, "实测蒸汽热焓")
                methods = sum(v is not None for v in (measured, q, h))
                if methods > 1:
                    raise CokeCalculationError("实测有效系数、燃料低位热值和蒸汽热焓不能同时生效")
                if any(v is not None and v < 0 for v in (quantity, measured, q, h)):
                    raise CokeCalculationError("原始数量及有效折标系数不能为负数，请核查能流方向")
                p = _optional_number(flow.pressure_mpa, "蒸汽绝对压力")
                t = _optional_number(flow.temperature_c, "蒸汽温度")
                reference = parameters["references"].get(flow.energy_id)
                conversion_trace = None
                coefficient, base, source = None, None, ""
                if reference and flow.energy_id in {"dry_clean_coal", "dry_coke"}:
                    if methods:
                        raise CokeCalculationError("干洗精煤、干全焦采用附录A固定系数，请移除实测系数或热值冲突输入")
                    _, base, value, location = reference
                    coefficient, source = Decimal(value), "GB 21342—2025 表" + location
                elif measured is not None:
                    if not flow.coefficient_unit or not flow.coefficient_unit.startswith("kgce/"):
                        raise CokeCalculationError("实测有效系数须明确kgce/数量单位")
                    coefficient, base = measured, flow.coefficient_unit[5:]
                    source = flow.source if flow.source.strip() else "实测有效系数"
                elif q is not None or h is not None:
                    if q is not None:
                        if flow.energy_id not in parameters["fuel_ids"]:
                            raise CokeCalculationError("实测低位热值只适用于燃料能源，不能用于电力、热力或耗能工质")
                        if flow.calorific_value_unit not in {"kJ/kg", "kJ/m³"}:
                            raise CokeCalculationError("实测低位热值单位须为kJ/kg或kJ/m³，并与数量维度匹配")
                        raw, base, method = q, flow.calorific_value_unit[3:], "实测收到基低位热值"
                    else:
                        if flow.energy_id not in parameters["steam_ids"]:
                            raise CokeCalculationError("实测热焓只适用于蒸汽")
                        raw, base, method = h, "kg", "实测蒸汽热焓"
                    denominator = Decimal(parameters["standard_coal_heat_kj_per_kgce"])
                    coefficient = raw / denominator
                    source = flow.source if flow.source.strip() else method
                    conversion_trace = {"method": method, "input_value": str(raw),
                        "input_unit": flow.calorific_value_unit if q is not None else "kJ/kg",
                        "expression": f"{raw} / {denominator}", "denominator_kj_per_kgce": str(denominator),
                        "coefficient": str(coefficient), "source": source,
                        "reference_version": parameters["version"], "basis": parameters["heat_basis"] if q is not None else parameters["steam_basis"]}
                elif reference:
                    _, base, value, location = reference
                    coefficient, source = Decimal(value), "GB 21342—2025 表" + location
                elif flow.energy_id in {"saturated_steam", "superheated_steam"}:
                    if flow.pressure_basis != "absolute":
                        raise CokeCalculationError("蒸汽参考查表必须使用绝对压力，不能将表压直接代入")
                    table = parameters["saturated_steam"] if flow.energy_id == "saturated_steam" else parameters["superheated_steam"]
                    node = find_steam_node(table, p, t)
                    if node:
                        coefficient, base = Decimal(node[3]), "kg"
                        source = "GB 21342—2025 表" + ("A.3" if flow.energy_id == "saturated_steam" else "A.4") + f" 绝对压力{p}MPa，{t}℃"
                elif flow.energy_id == "standard_coal":
                    coefficient, base, source = Decimal(1), "kgce", "已折标能流，单位换算"
                value = None
                reason = ""
                if quantity is None:
                    reason = "缺少能流数量"
                elif coefficient is None:
                    reason = "缺少有效系数，或蒸汽不在精确表列节点；未自动外推"
                else:
                    value = quantity * _conversion(flow.unit, base, parameters) * coefficient
                rows.append(FlowValue(flow, coefficient, "kgce/" + base if base else None, source, value, reason, conversion_trace))
                grouped.setdefault(flow.component, []).append(value)
            for key, values in grouped.items():
                totals[key] = None if any(v is None for v in values) else sum(values, Decimal(0))
    except DecimalException as exc:
        raise CokeCalculationError("能流折标超出项目数值配置范围") from exc
    if flows:
        warnings.append("请核查内部煤气、化产品及回收热量的统计边界；每股能流只计一次。")
    return CokeFlowResult(tuple(rows), totals, tuple(warnings))


def normalize_energy(*, mode, totals=None, flows=None, zero_components=(), dry_coke_output_t, external_services_status):
    if mode == "totals":
        if flows is not None or zero_components:
            raise CokeCalculationError("五分量总量与原始能流明细不能同时生效")
        return CokeEnergyInput(**(totals or {}), dry_coke_output_t=dry_coke_output_t,
                               external_services_status=external_services_status), None
    if mode == "flows":
        if totals is not None:
            raise CokeCalculationError("五分量总量与原始能流明细不能同时生效")
        result = aggregate_flows(flows or (), zero_components=zero_components)
        return result.energy_input(dry_coke_output_t, external_services_status), result
    raise CokeCalculationError("请选择已折标总量或原始能流明细")
