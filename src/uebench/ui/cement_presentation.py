"""水泥评价结果的只读 HTML。"""

from html import escape

from uebench.application.cement_reporting import cement_metric_view
from uebench.domain.models import GRADE_LABELS, Grade

from .result_checks import CEMENT_CHECK, quantity_check
from .sectioned_report import cement_summary_html, comparisons_html, metric_table, report_inputs_html, report_results_html, section

__all__ = ["report_inputs_html", "report_results_html", "result_html"]


def result_html(result):
    body = cement_summary_html(GRADE_LABELS[item.grade] for item in result.results)
    line_ids = list(dict.fromkeys(item.line_id for item in result.results))
    for line_id in line_ids:
        items = [i for i in result.results if i.line_id == line_id]
        body += f"<h3>{escape(items[0].line_name or '生产线')}</h3>"
        notes = list(dict.fromkeys(warning for item in items for warning in item.warnings))
        for item in items:
            if item.grade in {Grade.INCOMPLETE, Grade.NOT_APPLICABLE}:
                continue
            check = quantity_check(item.actual_value, item.corrected_thresholds.values(), item.unit, CEMENT_CHECK)
            if check:
                notes.append(f"{item.indicator_name} · {check}")
        if notes:
            body += section("数据检查", notes)
        metrics = [cement_metric_view(item) for item in items]
        body += metric_table(metrics) + comparisons_html(metrics)
        references = dict.fromkeys(" ".join(part for part in (ref.clause, ref.table) if part)
                                   for item in items for ref in item.source_references if ref.clause or ref.table)
        if references:
            body += section("判级依据", references)
    return body
