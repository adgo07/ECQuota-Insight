"""水泥评价结果的只读 HTML。"""

from html import escape

from uebench.application.reporting import _display_two_places, _plain
from uebench.domain.models import GRADE_LABELS

from .sectioned_report import metric_table, report_inputs_html, report_results_html, section

__all__ = ["report_inputs_html", "report_results_html", "result_html"]


def result_html(result):
    body = ""
    line_ids = list(dict.fromkeys(item.line_id for item in result.results))
    for line_id in line_ids:
        items = [i for i in result.results if i.line_id == line_id]
        body += f"<h3>{escape(items[0].line_name or '生产线')}</h3>"
        body += metric_table((i.indicator_name, "—" if i.actual_value is None else _display_two_places(i.actual_value),
            i.unit, GRADE_LABELS[i.grade], " / ".join(_plain(v) for v in i.base_thresholds.values()),
            " / ".join(_plain(v) for v in i.corrected_thresholds.values())) for i in items)
        body += section("数据检查", list(dict.fromkeys(w for i in items for w in i.warnings))) if any(i.warnings for i in items) else ""
    return body
