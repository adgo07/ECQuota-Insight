"""焦炭保存快照投影；复用现有多指标报告载体和两页签，不运行计算器。"""
from dataclasses import dataclass
from decimal import Decimal
from .coke_records import require_complete
from .reporting import ReportField, CementReportView, CementLineReport, CementMetricView, _local_datetime_text, _display_two_places, display_limit_field, saved_period, upper_limit_comparison
from uebench.domain.models import GRADE_LABELS, Grade
from uebench.domain.gb21342 import LABELS, MIXED_GAS_HOURS_LABEL, TOTAL_HEATING_HOURS_LABEL


# 早期能流快照没有规则参数。此表来自保存版本的换算定义。
_LEGACY_UNIT_CONVERSIONS = (
    ("t", "kg", "1000"), ("kg", "t", "0.001"), ("tce", "kgce", "1000"),
    ("MWh", "kWh", "1000"), ("GJ", "MJ", "1000"),
)
_LEGACY_FLOW_NAMES = {
    "dry_clean_coal": "干洗精煤", "dry_coke": "干全焦", "coal_tar": "高温煤焦油（干基）",
    "crude_benzene": "粗苯", "coke_oven_gas": "焦炉煤气", "blast_furnace_gas": "高炉煤气",
    "converter_gas": "转炉煤气", "natural_gas": "天然气", "diesel": "柴油", "gasoline": "汽油",
    "electricity": "电力（当量值）", "heat": "热力（当量值）", "fresh_water": "新水", "soft_water": "软化水",
    "compressed_air": "压缩空气", "oxygen": "氧气", "nitrogen_byproduct": "氮气（做副产品）",
    "nitrogen_main": "氮气（做主产品）",
    "saturated_steam": "饱和蒸汽", "superheated_steam": "过热蒸汽", "standard_coal": "已折标能流",
}
_MEASURED_METHODS = ("实测有效系数", "实测收到基低位热值", "实测蒸汽热焓")
_LEGACY_SOURCE_WARNINGS = {f"{method}来源待补，请保留报告期计量依据。" for method in _MEASURED_METHODS}
_LEGACY_SOURCE_LABELS = {f"{method}（来源待补）": method for method in _MEASURED_METHODS}


def coke_flow_report_warnings(flows):
    return tuple(warning for warning in flows["warnings"] if warning not in _LEGACY_SOURCE_WARNINGS) if flows else ()


def coke_heating_report_fields(hours):
    if hours is None:
        return ()
    return (
        ReportField("", MIXED_GAS_HOURS_LABEL, hours["mixed_gas_hours"] or "待确定", "h"),
        ReportField("", TOTAL_HEATING_HOURS_LABEL, hours["total_heating_hours"] or "待确定", "h"),
        ReportField("", "混合煤气使用时间比例取值依据",
                    f"同一评价对象、同一统计期的{MIXED_GAS_HOURS_LABEL} ÷ {TOTAL_HEATING_HOURS_LABEL}", ""),
    )


def coke_flow_report_fields(flows, flow_reference):
    """投影保存时能流、单位换算与折标依据。"""
    if not flows:
        return ()
    conversion_rows = flow_reference.get("unit_conversions", _LEGACY_UNIT_CONVERSIONS)
    conversions = {(source, target): factor for source, target, factor in conversion_rows}
    references = flow_reference.get("references", {})
    fields = []
    for row in flows["rows"]:
        flow = row["flow"]
        energy_id = flow["energy_id"]
        name = references.get(energy_id, (_LEGACY_FLOW_NAMES.get(energy_id, "其他能源或工质"),))[0]
        label = f"{LABELS[flow['component']]} · {name}"
        quantity = f"{flow['quantity']} {flow['unit']}"
        if row["energy_kgce"] is None:
            value = row["reason"] or "折标量待确定"
        else:
            coefficient_unit = row["coefficient_unit"]
            base = coefficient_unit.removeprefix("kgce/")
            factor = conversions.get((flow["unit"], base))
            if flow["unit"] == base:
                value = f"{quantity} × {row['coefficient']} {coefficient_unit} = {row['energy_kgce']} kgce"
            elif factor is not None:
                value = (f"{quantity} × ({factor} {base}/{flow['unit']}) × "
                         f"{row['coefficient']} {coefficient_unit} = {row['energy_kgce']} kgce")
            else:
                value = f"{quantity}；折标量 {row['energy_kgce']} kgce；换算依据未记录"
        fields.append(ReportField("", label, value, ""))
        source = row["coefficient_source"]
        if not (flow.get("source") or "").strip():
            source = _LEGACY_SOURCE_LABELS.get(source, source)
        if source:
            fields.append(ReportField("", "系数来源", source, ""))
        trace = row.get("conversion_trace")
        if trace:
            fields.extend((
                ReportField("", trace["method"], trace["input_value"], trace["input_unit"]),
                ReportField("", "实测折标换算",
                            f"{trace['input_value']} {trace['input_unit']} ÷ "
                            f"{trace['denominator_kj_per_kgce']} kJ/kgce = {trace['coefficient']} {row['coefficient_unit']}", ""),
                ReportField("", "换算依据", trace["basis"], ""),
            ))
    return tuple(fields)


@dataclass(frozen=True)
class CokeReportView(CementReportView):
    """焦炭保存快照的报告视图。"""


def build_coke_report_view(request, result, snapshot):
    require_complete(request, result, snapshot, historical=True)
    saved = result.coke_payload["assessment"]
    values = request.coke_payload["assessment"]
    energy = saved["energy"]
    def field(label, value, unit=""):
        return ReportField("", label, "待确定" if value is None else str(value), unit)
    information = (
        field("标准", f"{snapshot.number} {snapshot.title}"),
        field("企业名称", request.organization_name or "未填写"),
        field("统计期", saved_period(request)),
        field("评价时间", _local_datetime_text(result.evaluated_at)),
    )
    inputs = [field(label, values["energy"][key], "t" if key == "dry_coke_output_t" else "kgce") for key,label in LABELS.items()]
    choices = {"heating_fuel": ("加热燃料", {"coke_oven_gas":"焦炉煤气","mixed_gas":"混合煤气","other":"其他","unknown":"待确定"}),
               "quenching_method": ("熄焦方式", {"dry":"干熄焦","wet":"湿熄焦","mixed":"干湿并存","unknown":"待确定"})}
    for key,(label, options) in choices.items():
        inputs.append(field(label, options.get(values.get(key), "待确定")))
    for key,label,unit in (("dry_volatile_pct","干基挥发分","%"),("total_moisture_pct","全水分","%"),
                           ("oven_age_years","炉龄","年")):
        inputs.append(field(label, values.get(key), unit))
    fuel = values.get("heating_fuel")
    ratio = values.get("mixed_gas_ratio") if fuel == "mixed_gas" else None
    if fuel in {"coke_oven_gas", "other"}:
        ratio = "不适用"
    inputs.append(field("混合煤气使用时间比例", ratio))
    inputs.extend(coke_heating_report_fields(request.coke_payload.get("heating_hours")))
    external = {"included_or_not_external":"不外属，或能耗已计入", "both_external_excluded":"两项全部外属且能耗均未计入", "partial_or_unknown":"部分或未知"}
    inputs.append(field("煤气净化及废水处理", external[values["energy"]["external_services_status"]]))
    actual = energy["actual_energy_kgce_per_t"]
    evaluation = energy["evaluation_energy_kgce_per_t"]
    limits = tuple(display_limit_field(v["grade"], GRADE_LABELS[Grade(v["grade"])]+"修正限额", v["threshold"], "kgce/t") for v in saved["levels"])
    bases = tuple(display_limit_field(v["grade"], GRADE_LABELS[Grade(v["grade"])]+"基准限额", v["base_threshold"], "kgce/t") for v in saved["levels"])
    comparison = upper_limit_comparison(evaluation, result.results[0].grade,
                                        {v["grade"]: v["threshold"] for v in saved["levels"]}, "kgce/t")
    metric = CementMetricView("评价能耗", _display_two_places(Decimal(evaluation)), evaluation, "kgce/t",
                              GRADE_LABELS[result.results[0].grade], limits, bases, comparison)
    calculations = [f"实际能耗：{actual} kgce/t",f"外属调整：{energy['adjustment_kgce_per_t']} kgce/t",
                    f"评价能耗：{evaluation} kgce/t"]
    for level, limit in zip(saved["levels"], limits, strict=True):
        if limit.full_value and Decimal(limit.full_value) != Decimal(limit.value):
            calculations.append(f"{limit.label}完整值：{limit.full_value} {limit.unit}")
        match = level["matched"]
        calculations.append(GRADE_LABELS[Grade(level["grade"])]+"："+("待确定" if match is None else "满足" if match else "不满足")
                            + ("；"+"；".join(level["undetermined_reasons"]) if level["undetermined_reasons"] else ""))
    levels = saved["levels"]
    if any(level["matched"] is True and any(lower["matched"] is not True for lower in levels[index + 1:])
           for index, level in enumerate(levels)):
        calculations.append("各级修正条件不同，按各自修正限额逐级比较。满足较高等级时，"
                            "其他等级仍可能不满足或待确定，表中保留各级比较结果。")
    threshold_by_grade = {level["grade"]: level["threshold"] for level in saved["levels"]}
    first, second = threshold_by_grade.get(Grade.LEVEL_1.value), threshold_by_grade.get(Grade.LEVEL_2.value)
    if first is not None and second is not None:
        if Decimal(first) == Decimal(second):
            calculations.append("依第5.3条表2修正后，1级与2级限额相同。各级适用条件及满足情况见上。")
    flow_reference = (snapshot.coke_rule_parameters or {}).get("flow_reference", {})
    inputs.extend(coke_flow_report_fields(request.coke_payload.get("flows"), flow_reference))
    oven = "顶装焦炉" if values["oven_type"] == "top_charging" else "捣固焦炉"
    basis = ("GB 21342—2025 §4表1、§5.3表2、§6.1.1及§6.2式（3）",)
    return CokeReportView(result.evaluation_id,"焦炭能耗对标报告",information,
        (CementLineReport(request.organization_name or "评价对象",oven,(metric,),tuple(inputs),tuple(calculations),basis),),(),
        ("同一统计期、同一常规焦炉类型；采用保存时输入、能流及计算结果。", *saved["warnings"]),result.rule_revision,result.rule_snapshot_sha256)
