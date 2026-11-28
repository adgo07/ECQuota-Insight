"""HTML 结果表与分组记录报告的共用展示。"""

from html import escape

from uebench.application.reporting import CementReportView
from uebench.application.scientific_symbols import symbols_html


def section(title, lines):
    return f"<h3>{escape(title)}</h3>" + "".join(f"<p>{symbols_html(line)}</p>" for line in lines)


def metric_table(metrics):
    rows = ["<table width='100%' cellpadding='6' border='1' cellspacing='0'><tr><th>指标</th><th>实际值</th><th>等级</th><th>基准上限 1/2/3</th><th>有效上限 1/2/3</th></tr>"]
    for name, actual, unit, grade, base, limits in metrics:
        rows.append("<tr>" + "".join(f"<td>{symbols_html(v)}</td>" for v in (name, f"{actual} {unit}", grade, base, limits)) + "</tr>")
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
