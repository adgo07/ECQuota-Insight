"""HTML 结果表与分组记录报告的共用展示。"""

from html import escape

from uebench.application.benchmark_display import RESULT_FILL, result_tone
from uebench.application.coke_reporting import CokeReportView
from uebench.application.reporting import CementReportView, grade_summary
from uebench.application.scientific_symbols import symbols_html


def section(title, lines):
    return f"<h3>{escape(title)}</h3>" + "".join(f"<p>{symbols_html(line)}</p>" for line in lines)


def metric_table(metrics):
    headers = ("指标", "实际值", "单位", "等级", "基准上限（1/2/3级）", "有效上限（1/2/3级）")
    rows = ["<table width='100%' cellpadding='6' cellspacing='1' bgcolor='#D6E1E8'><tr>"]
    rows.extend(f"<th bgcolor='#EAF0F5' align='left'>{h}</th>" for h in headers)
    rows.append("</tr>")
    for index, metric in enumerate(metrics):
        fill = "#FFFFFF" if index % 2 == 0 else "#F5F8FA"
        rows.append(f"<tr bgcolor='{fill}'>")
        base = " / ".join(f.value for f in metric.base_thresholds) or "—"
        limits = " / ".join(f.value for f in metric.thresholds) or "—"
        for col, value in enumerate((metric.name, metric.actual, metric.unit, metric.grade, base, limits)):
            if col == 3:
                rows.append(f"<td bgcolor='{RESULT_FILL[result_tone(metric.grade)]}'><b>{symbols_html(value)}</b></td>")
            else:
                rows.append(f"<td>{symbols_html(value)}</td>")
        rows.append("</tr>")
    return "".join(rows) + "</table>"


def cement_summary_html(grades):
    return f"<p><b>分项结果　{escape(grade_summary(grades))}</b></p><p>有效上限为按该指标适用的海拔或熟料配比修正后的限值。</p>"


def comparisons_html(metrics):
    return "".join(f"<p>{symbols_html(m.name)}：{symbols_html(m.comparison)}</p>" for m in metrics if m.comparison)


def report_results_html(view):
    body = "" if isinstance(view, CokeReportView) else cement_summary_html(m.grade for line in view.lines for m in line.metrics)
    body += section("基本信息", (f"{f.label}：{f.value} {f.unit}".strip() for f in view.information))
    for line in view.lines:
        body += f"<h3>{escape(line.name)} · {escape(line.mode)}</h3>"
        body += metric_table(line.metrics) + comparisons_html(line.metrics)
    return body


def report_inputs_html(view):
    body = ""
    for line in view.lines:
        body += section(f"{line.name} · 输入数据", (f"{f.label}：{f.value} {f.unit}".strip() for f in line.inputs))
        body += section(f"{line.name} · 计算与依据", (*line.calculations, *line.basis))
    if view.shared:
        body += section("共用系统分摊", view.shared)
    return body + section("统计范围与解释", view.explanations)


def structured_history_html(view):
    """呈现保存的分组报告视图。"""
    if isinstance(view, CementReportView):
        return report_results_html(view), report_inputs_html(view)
    return None
