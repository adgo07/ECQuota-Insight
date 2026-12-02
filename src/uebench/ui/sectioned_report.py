"""HTML 结果表与分组记录报告的共用展示。"""

from html import escape

from uebench.application.benchmark_display import RESULT_FILL, result_tone
from uebench.application.reporting import CementReportView
from uebench.application.scientific_symbols import symbols_html


def section(title, lines):
    return f"<h3>{escape(title)}</h3>" + "".join(f"<p>{symbols_html(line)}</p>" for line in lines)


def metric_table(metrics):
    headers = ("指标", "实际值", "等级", "基准上限 1/2/3", "有效上限 1/2/3")
    rows = ["<table width='100%' cellpadding='6' cellspacing='1' bgcolor='#D6E1E8'><tr>"]
    rows.extend(f"<th bgcolor='#EAF0F5' align='left'>{h}</th>" for h in headers)
    rows.append("</tr>")
    for index, (name, actual, unit, grade, base, limits) in enumerate(metrics):
        fill = "#FFFFFF" if index % 2 == 0 else "#F5F8FA"
        rows.append(f"<tr bgcolor='{fill}'>")
        for col, value in enumerate((name, f"{actual} {unit}", grade, base, limits)):
            if col == 2:
                rows.append(f"<td bgcolor='{RESULT_FILL[result_tone(grade)]}'><b>{symbols_html(value)}</b></td>")
            else:
                rows.append(f"<td>{symbols_html(value)}</td>")
        rows.append("</tr>")
    return "".join(rows) + "</table>"


def report_results_html(view):
    body = section("基本信息", (f"{f.label}：{f.value} {f.unit}".strip() for f in view.information))
    for line in view.lines:
        body += f"<h3>{escape(line.name)} · {escape(line.mode)}</h3>"
        body += metric_table((i.name, i.actual, i.unit, i.grade,
            " / ".join(f.value for f in i.base_thresholds), " / ".join(f.value for f in i.thresholds)) for i in line.metrics)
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
