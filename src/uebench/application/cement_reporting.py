"""水泥UI/Word同源视图；只读三件保存快照，绝不调用Engine。"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext

from .gb16780 import MODE_LABELS, completeness_problems
from .scientific_symbols import display_unit
from .reporting import (
    CementLineReport, CementMetricView, CementReportView, ReportField,
    display_limit_field, upper_limit_comparison, _display_two_places, _local_datetime_text, _plain, _saved_snapshot_hash, saved_period,
)
from uebench.domain.gb16780 import DEDUCTIONS, NODE_LABELS, adopted
from uebench.domain.models import GRADE_LABELS, Grade

SHARED_LABELS = {"clinker_fuel": "共用熟料燃料", "clinker_electricity": "共用熟料用电",
                 "cement_auxiliary": "共用水泥辅助用电", "cement_preparation": "共用水泥制备工段用电"}
SCOPE = (
    "熟料：原燃料进入厂区至熟料产出的主要及辅助生产过程；不含基建、技改项目建设用能。",
    "水泥：原燃料进入厂区至水泥出厂的主要及辅助生产过程；制备工段自调配库底至水泥成品入库。",
    "四项扣除按同一期、同一窑系统边界分别统计，仅在原始总量仍包含时填写；余热及四项仅在源端扣一次。",
)


def _boundary_comparison(item, shown: str) -> str:
    actual = item.actual_value
    rounded = Decimal(shown)
    comparisons = []
    for key, limit in item.corrected_thresholds.items():
        same_display = rounded == Decimal(_display_two_places(limit))
        changed_comparison = (actual <= limit) != (rounded <= limit)
        if same_display or changed_comparison:
            direction = "高于" if actual > limit else "低于" if actual < limit else "等于"
            comparisons.append(f"{direction}{GRADE_LABELS[Grade(key)]}限额 {_plain(limit)} {item.unit}")
    if not comparisons:
        return ""
    return f"{item.indicator_name}完整比较值：{_plain(actual)} {item.unit}；{'、'.join(comparisons)}。"


def cement_metric_view(item):
    unit = display_unit(item.unit)

    def fields(values, suffix):
        return tuple(display_limit_field(grade.value, f"{GRADE_LABELS[grade]}{suffix}", values[grade.value], unit)
                     for grade in (Grade.LEVEL_1, Grade.LEVEL_2, Grade.LEVEL_3) if grade.value in values)

    shown = "—" if item.actual_value is None else _display_two_places(item.actual_value)
    return CementMetricView(item.indicator_name, shown, _plain(item.actual_value), unit,
                            GRADE_LABELS[item.grade], fields(item.corrected_thresholds, "有效上限"),
                            fields(item.base_thresholds, "基准上限"),
                            upper_limit_comparison(item.actual_value, item.grade, item.corrected_thresholds, unit))


def build_cement_report_view(request, result, snapshot):
    from uebench.domain.cement_history import HistoricalCementStandard
    if isinstance(snapshot, HistoricalCementStandard):
        return _historical_report(request, result, snapshot)
    if snapshot.rule_revision == 2 and request.product_id == "cement-assessment":
        # PR38未发布r2多线只读；不改变规则身份，不调用Engine。
        pass
    elif not adopted(snapshot):
        raise ValueError("历史水泥规则未采用V1.2；保留原结果只读查看，不生成V1.2报告。")
    if result.rule_snapshot_sha256 != _saved_snapshot_hash(snapshot):
        raise ValueError("保存的水泥规则快照校验不一致，无法生成报告。")
    problems = completeness_problems(request, result, snapshot, historical_read=True)
    if problems:
        raise ValueError("水泥保存快照不完整，无法导出：" + "；".join(problems))
    product = next((p for p in snapshot.products if p.id == request.product_id), None)
    if product is None:
        raise ValueError("保存的水泥规则快照缺少对应产品，无法生成报告。")
    definitions = {d.key: d for d in product.input_definitions}
    shared_names = {item.shared_id: f"共用系统{index}" for index, item in enumerate(request.cement_shared_energy, 1)}
    lines = []
    for line in request.cement_lines:
        fields = []
        # 使用保存规则的词与单位；空白扣除也明确显示，不能补造成活动不存在。
        for key, definition in definitions.items():
            supplied = line.inputs.get(key)
            if key in DEDUCTIONS and line.production_mode == "purchased_clinker_grinding":
                continue
            if supplied is None or supplied.value in (None, ""):
                if key in DEDUCTIONS:
                    fields.append(ReportField(key, definition.label, "未填（无需软件额外扣除）", definition.unit or ""))
                continue
            if key == "cement.clinker_percent":
                fields.append(display_limit_field(key, definition.label, supplied.value, supplied.unit or "%"))
            else:
                fields.append(ReportField(key, definition.label, _plain(supplied.value), supplied.unit or definition.unit or ""))
        supplied_g = line.inputs.get("cement.clinker_percent")
        if supplied_g is not None and supplied_g.value not in (None, ""):
            with localcontext() as context:
                context.prec = 28
                context.rounding = ROUND_HALF_EVEN
                difference = Decimal(str(supplied_g.value)) - Decimal(75)
            fields.append(display_limit_field("clinker_percent_difference", "熟料配比与75%的百分点差（g−75）",
                                      difference, "百分点"))
        for fuel in line.fuels:
            fields += [ReportField("fuel_mass", f"{fuel.energy_name}实物量", _plain(fuel.mass_kg), "kg"),
                       ReportField("fuel_heat", f"{fuel.energy_name}低位发热量", _plain(fuel.low_calorific_value_kj_per_kg), "kJ/kg")]
        metrics, calculations, basis, document_calculations = [], [], [], []
        for item in result.results:
            if item.line_id != line.line_id:
                continue
            metric = cement_metric_view(item)
            metrics.append(metric)
            comparison = "" if item.actual_value is None else _boundary_comparison(item, metric.actual)
            exact_limits = " / ".join(f.full_value for f in metric.thresholds)
            exact_base = " / ".join(f.full_value for f in metric.base_thresholds)
            if exact_limits:
                full_limits = f"{metric.name}完整上限（1/2/3级）：基准 {exact_base}，有效 {exact_limits} {metric.unit}"
                calculations.append(full_limits)
                if any(Decimal(f.value) != Decimal(f.full_value) for f in (*metric.base_thresholds, *metric.thresholds)):
                    document_calculations.append(full_limits)
            for step in item.calculation_trace:
                if step.operation in {"cement_formula", "allocation"} or step.label == NODE_LABELS["K"]:
                    label, expression = step.label, step.expression
                    if step.operation == "allocation":
                        for shared_id, name in shared_names.items():
                            label = label.replace("：" + shared_id, "：" + name)
                    if label == NODE_LABELS["e_sh_before"]:
                        label = "扣除前熟料煤耗（已扣余热）"
                    expression = expression.replace("e_sh_before", "扣除前熟料煤耗（已扣余热）")
                    expression = expression.replace("H/(Q_BM", "Σ(m_i×Q_idw)/(Q_BM").replace("H/Q_BM", "Σ(m_i×Q_idw)/Q_BM")
                    expression = expression.replace("；Issue001内部解释", "").replace("V1.2软件解释（2019技术参考）", "2019版技术参考")
                    formula = "" if step.label == NODE_LABELS["K"] else f"（{expression}）"
                    calculations.append(f"{label}{formula}：{_plain(step.value)} {step.unit or ''}".strip())
                    document_value = _plain(step.value)
                    if step.value is not None:
                        try:
                            numeric_value = Decimal(document_value)
                        except InvalidOperation:
                            pass
                        else:
                            if numeric_value.is_finite():
                                document_value = (format(numeric_value, ".6g") if step.label == NODE_LABELS["K"]
                                                  else _display_two_places(numeric_value))
                    document_calculations.append(f"{label}{formula}：{document_value} {step.unit or ''}".strip())
            if item.actual_value is not None:
                calculations.append(f"{item.indicator_name}完整比较值：{_plain(item.actual_value)} {item.unit}；保存等级：{GRADE_LABELS[item.grade]}")
            if comparison:
                document_calculations.append(comparison)
            for ref in item.source_references:
                basis.append(f"{ref.standard_number} 第{ref.page}页 {ref.clause or ''} {ref.table or ''}".strip())
            basis.extend(item.warnings)
        for field in fields:
            if field.full_value and Decimal(field.full_value) != Decimal(field.value):
                full_input = f"{field.label}完整值：{field.full_value} {field.unit}"
                calculations.append(full_input)
                document_calculations.append(full_input)
        lines.append(CementLineReport(line.line_name, MODE_LABELS[line.production_mode], tuple(metrics), tuple(fields),
                                      tuple(dict.fromkeys(calculations)), tuple(dict.fromkeys(basis)),
                                      tuple(dict.fromkeys(document_calculations))))
    names = {line.line_id: line.line_name for line in request.cement_lines}
    shared = []
    for item in request.cement_shared_energy:
        participants = "、".join(names[x] for x in item.line_ids)
        if item.fuels:
            amount = "；".join(f"{f.energy_name} {_plain(f.mass_kg)} kg，低位发热量 {_plain(f.low_calorific_value_kj_per_kg)} kJ/kg" for f in item.fuels)
        else:
            amount = f"{_plain(item.amount.value)} {item.amount.unit or 'kWh'}"
        shared.append(f"{SHARED_LABELS[item.target]}：{amount}；参与生产线：{participants}；按适用产品产量比例分摊。")
    explanations = [*SCOPE,
        "各指标分别判级，不合成熟料总等级，不判企业建设属性的限定值/准入值符合性。",
        "等级采用保存时的完整计算值与有效阈值比较；两位小数仅供展示，未重新运行计算器。",
        "部分外购熟料时，软件按本企业熟料单位产品综合煤耗 e_sh 计算式（8）。",
        "水泥综合能耗3级限值按软件采用的顺序，先作海拔修正，再作熟料配比修正，计算式为 94K + 1.20(g−75)。",
        "协同处置和替代燃料的分项扣除方法参考2019年征求意见稿附录C.1式（C.1）和C.2式（C.3）。"
        "水泥综合能耗按2021版式（8）计算。"]
    if any(line.inputs.get("site.altitude_m") for line in request.cement_lines):
        explanations.append("海拔严格大于1500m时修正适用四项3级，软件扩展口径不限企业建设属性；表3不作海拔修正。")
    document_explanations = tuple(text.replace("，未重新运行计算器", "") for text in explanations)
    return CementReportView(result.evaluation_id, "GB 16780—2021 水泥分线能耗等级评价报告", (
        ReportField("standard", "标准", f"{result.standard_number} {result.standard_title}"),
        ReportField("organization", "企业名称", request.organization_name or "未填写"),
        ReportField("period", "统计期", saved_period(request)),
        ReportField("evaluation_date", "评价日期", request.evaluation_date.isoformat()),
        ReportField("evaluated_at", "评价时间", _local_datetime_text(result.evaluated_at)),
    ), tuple(lines), tuple(shared), tuple(explanations), snapshot.rule_revision, result.rule_snapshot_sha256,
        document_explanations)


def _historical_report(request, result, snapshot):
    from uebench.domain.cement_history import HistoricalCementRequest, original_hash
    if (not isinstance(request, HistoricalCementRequest)
            or result.rule_revision != 2 or result.product_id != request.product_id
            or result.standard_id != snapshot.id or request.standard_id != snapshot.id
            or result.standard_number != snapshot.number or result.standard_version != snapshot.version
            or request.product_id not in {p.id for p in snapshot.products}
            or result.rule_snapshot_sha256 != original_hash(snapshot)):
        raise ValueError("历史水泥保存快照身份或原始哈希不一致")
    expected = {"cement.comprehensive_energy", "clinker.comprehensive", "clinker.coal",
                "clinker.electricity", "cement-preparation.electricity"}
    mode = request.inputs.get("production_mode")
    mode = mode.value if mode else None
    applicable = {"integrated": expected, "partial_purchased": expected,
                  "clinker_only": {"clinker.comprehensive", "clinker.coal", "clinker.electricity"},
                  "grinding_station": {"cement-preparation.electricity"}}.get(mode)
    if (applicable is None or len(result.results) != 5
            or {item.indicator_id for item in result.results} != expected):
        raise ValueError("历史水泥模式或保存指标不完整，不能生成报告")
    for item in result.results:
        if item.indicator_id not in applicable:
            if item.grade is not Grade.NOT_APPLICABLE or item.actual_value is not None:
                raise ValueError("历史水泥不适用指标状态不一致")
        elif (item.grade in {Grade.INCOMPLETE, Grade.NOT_APPLICABLE}
                or item.actual_value is None or not item.actual_value.is_finite()
                or set(item.corrected_thresholds) != {"LEVEL_1", "LEVEL_2", "LEVEL_3"}
                or any(not value.is_finite() for value in item.corrected_thresholds.values())):
            raise ValueError("历史水泥保存结果不完整，不能生成报告")
    definitions = {field.key: field for product in snapshot.products for field in product.input_definitions}
    definitions.update({field.key: field for product in snapshot.products for indicator in product.indicators for field in indicator.input_definitions})
    fields = list(ReportField(key, definitions[key].label if key in definitions else "保存时输入", _plain(value.value), value.unit or "")
                   for key, value in request.inputs.items())
    if request.cement_details:
        for fuel in request.cement_details.fuel_lines:
            fields.extend((ReportField("fuel", fuel.name + "实物量", _plain(fuel.amount_kg), "kg"),
                           ReportField("heat", fuel.name + "低位发热量", _plain(fuel.low_heat_kj_per_kg), "kJ/kg")))
            if fuel.source_note:
                fields.append(ReportField("fuel_source", fuel.name + "来源说明", fuel.source_note))
    shared = tuple(f"{'熟料' if item.product == 'clinker' else '水泥'} / {definitions[item.target_input_key].label if item.target_input_key in definitions else '共用能耗'}：原总量{_plain(item.original_amount)} {item.unit}；目标生产线{item.target_line_id}；产量依据" + "、".join(f"{key}: {_plain(value)} t" for key, value in item.line_production_t.items()) + (f"；来源说明：{item.source_note}" if item.source_note else "")
                   for item in (request.cement_details.shared_allocations if request.cement_details else []))
    metrics = tuple(cement_metric_view(item) for item in result.results)
    steps = tuple(step for item in result.results for step in item.calculation_trace)
    saved_calculations = tuple(f"{step.label}：{_plain(step.value)} {step.unit or ''}" for step in steps)
    named_calculations = tuple(dict.fromkeys(
        text.strip() for step, text in zip(steps, saved_calculations)
        if step.label != step.operation and step.operation != "grade_comparison"
    ))
    full_limits = tuple(f"{metric.name} · {field.label}完整值：{field.full_value} {field.unit}"
                        for metric in metrics for field in (*metric.base_thresholds, *metric.thresholds)
                        if field.full_value and Decimal(field.value) != Decimal(field.full_value))
    warnings = tuple(dict.fromkeys(warning for item in result.results for warning in item.warnings))
    display_warnings = tuple(
        warning.removeprefix("ECQ-STD-GB16780-001：").removeprefix("ECQ-STD-GB16780-003：")
        for warning in warnings
    )
    document_explanations = (
        "历史r2只读投影；保留保存值、等级及原始规则哈希，不重新计算或转换为r3。",
        *snapshot.corrections, *warnings,
    )
    return CementReportView(result.evaluation_id, "历史水泥评价报告（保存时结果）",
               (ReportField("standard", "标准", snapshot.number + " " + snapshot.title),
                ReportField("organization", "企业名称", request.organization_name or "未填写"),
                ReportField("date", "评价日期", request.evaluation_date.isoformat()),
                ReportField("evaluated", "评价时间", _local_datetime_text(result.evaluated_at)),
                ReportField("period", "统计期", saved_period(request))),
               (CementLineReport("保存时评价", {"integrated": "一体化生产", "partial_purchased": "部分外购熟料", "clinker_only": "仅熟料生产", "grinding_station": "水泥粉磨站"}.get(mode, "历史生产模式"), metrics, tuple(fields), named_calculations + full_limits,
                   tuple(dict.fromkeys(f"{ref.standard_number} 第{ref.page}页 {ref.clause or ''} {ref.table or ''} {ref.note or ''}" for item in result.results for ref in item.source_references)),
                   saved_calculations + full_limits),), shared,
               ("历史记录展示保存时的数值和等级。", *display_warnings), snapshot.rule_revision,
               result.rule_snapshot_sha256, tuple(dict.fromkeys(document_explanations)))
