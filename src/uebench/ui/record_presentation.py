"""只读历史记录的通用 HTML，数据来自保存的输入、结果及规则快照。"""

from uebench.application.gb29446 import decode_period_notes
from uebench.application.scientific_symbols import symbols_html
from uebench.domain.models import GRADE_LABELS, Grade

from .presentation import format_local_date, format_local_datetime


def rich_lines(lines):
    return symbols_html("\n".join(lines))


def section(title, lines):
    return f'<h3 style="color:#18364F; font-size:16px; margin-top:22px;">{title}</h3><p style="line-height:160%;">{rich_lines(lines)}</p>'


def history_basics(request, result):
    period = "未记录"
    if (request.notes or "").startswith("核算周期："):
        code, custom, _ = decode_period_notes(request.notes)
        period = custom if code == "自定义" else code
    basic = [f"标准：{result.standard_number} {result.standard_title}",
             f"企业名称：{request.organization_name or '未填写企业名称'}", f"统计期：{period}",
             f"评价时间：{format_local_datetime(result.evaluated_at)}", f"评价日期：{format_local_date(request.evaluation_date)}"]
    return basic


def snapshot_history_html(loaded, *, labels_for=None, input_keys=None, warning_for=None):
    request, result, snapshot = loaded
    basic = history_basics(request, result)
    product = next((p for p in snapshot.products if p.id == request.product_id), None)
    inputs = []
    if product:
        labels = labels_for(snapshot, product) if labels_for else {}
        definitions = list(product.input_definitions) + [d for i in product.indicators for d in i.input_definitions]
        labels.update({d.key: labels.get(d.key, d.label) for d in definitions})
        for key, value in request.inputs.items():
            if input_keys is not None and key not in input_keys:
                continue
            inputs.append(f"{labels.get(key, '保存的输入项')}：{value.value} {value.unit or ''}".strip())
    else:
        inputs.append("保存的规则快照缺少对应产品定义，未从当前规则补充字段名称。")
    for item in result.results:
        label = GRADE_LABELS[item.grade]
        basic += [f"指标：{item.indicator_name}", f"实际值：{item.actual_value if item.actual_value is not None else '未记录'} {item.unit}", f"等级：{label}"]
        if item.grade is Grade.INCOMPLETE:
            basic.append("数据不完整，未形成正常等级或符合性结论。")
        basic += [f"{GRADE_LABELS[Grade(key)]}上限：{value} {item.unit}" for key, value in item.corrected_thresholds.items()]
        inputs += [f"标准依据：{ref.standard_number} 第{ref.page}页 {ref.clause or ''} {ref.table or ''}" for ref in item.source_references]
        if product:
            inputs += [warning_for(w, snapshot, product) if warning_for else w for w in item.warnings]
    for energy in request.energy_lines:
        inputs.append(f"能源明细：{energy.energy_name}，{'输入' if energy.direction == 'input' else '输出'} {energy.amount} {energy.unit}；折标系数 {energy.standard_coal_coefficient} {energy.coefficient_unit}；分摊比例 {energy.allocation_ratio}")
    for line in request.production_lines:
        inputs.append(f"产量明细：{line.product_name}，{line.quantity} {line.unit}；折算系数 {line.conversion_factor}；{'合格' if line.qualified else '不合格'}")
    return section("保存时信息与结果", basic), section("保存的输入与依据", inputs)
