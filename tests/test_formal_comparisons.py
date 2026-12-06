"""正式结果卡、记录回读与 Word 的等级解释必须投影同一份保存结果。"""
from decimal import Decimal
from html import unescape

from docx import Document
import pytest

from uebench.application.gb29446 import encode_period_notes
from uebench.application.reporting import build_report_view, upper_limit_comparison
from uebench.domain.models import Grade
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui.cement_presentation import result_html as cement_result_html
from uebench.ui.sectioned_report import report_inputs_html, report_results_html
from .test_gb16780_application import cement_context
from .test_gb16780_core import golden_request, put
from .test_gb29446_word_report import _detail, _r3


@pytest.mark.parametrize(("actual", "grade", "expected"), [
    ("6.272", Grade.LEVEL_2, "6.272 kW·h/t > 1级上限 5.00 且 ≤ 2级上限 7.00，判为2级"),
    ("8.50000001", Grade.NOT_QUALIFIED, "8.50000001 kW·h/t 超过3级上限 8.5"),
    ("5.00000001", Grade.LEVEL_2, "5.00000001 kW·h/t > 1级上限 5 且 ≤ 2级上限 7"),
])
def test_coal_comparison_retains_saved_grade_and_only_uses_display_precision_when_unambiguous(actual, grade, expected):
    limits = {"LEVEL_1": Decimal(5), "LEVEL_2": Decimal(7), "LEVEL_3": Decimal("8.5")}
    assert expected in upper_limit_comparison(actual, grade, limits, "kW·h/t", show_full_actual=True)


def test_coal_archived_word_and_result_view_match(tmp_path):
    standard = _r3()
    request, result = _detail(standard, "560", "100")
    view = build_report_view(request, result, standard)
    assert [field.value for field in view.thresholds] == ["5.00", "7.00", "8.50"]
    path = WordReportWriter().write(view, tmp_path / "选煤结果.docx")
    assert view.comparison in [para.text for para in Document(path).paragraphs]


def integrated_cement_request():
    request = golden_request()
    request.organization_name = "宁夏青舟水泥有限公司"
    request.notes = encode_period_notes("全年", "", "", year="2025")
    line = request.cement_lines[0]
    line.production_mode = "integrated"
    line.clinker_ratio_mode = "automatic"
    line.inputs.clear()
    for key, value in {
        "site.altitude_m": "1120", "clinker.production_t": "2400000",
        "cement.clinker_consumption_t": "2300000", "cement.production_t": "3000000",
        "fuel.standard_coal_heat_kj_per_kgce": "29307", "clinker.electricity_kwh": "140000000",
        "heat.generation_kwh": "20000000", "heat.own_use_kwh": "1500000",
        "cement.grinding_packaging_kwh": "95000000", "cement.additives_preprocessing_kwh": "0",
        "cement.gypsum_preprocessing_kwh": "0", "cement.auxiliary_kwh": "6000000",
        "cement.preparation_fuel_kgce": "1200000", "cement.preparation_electricity_kwh": "78000000",
    }.items():
        put(line, key, value)
    line.fuels[0].energy_name = "原煤"
    line.fuels[0].mass_kg = "300000000"
    line.fuels[0].low_calorific_value_kj_per_kg = "20900"
    return request


def test_integrated_cement_summary_matches_word_and_full_values_remain_in_detail(cement_context, tmp_path):
    result = cement_context.application.evaluate(integrated_cement_request())
    view = cement_context.application.get_report_view(result.evaluation_id)
    metric = next(m for m in view.lines[0].metrics if m.name == "水泥单位产品综合能耗")
    assert (metric.actual, metric.grade) == ("77.65", "1级")
    assert [field.value for field in metric.thresholds] == ["81.83", "88.92", "96.00"]
    exact_limit = "81.83333333333333333333333334"
    assert metric.thresholds[0].full_value == exact_limit
    assert exact_limit in report_inputs_html(view)
    for html in (cement_result_html(result), report_results_html(view)):
        assert exact_limit not in html
        assert "1级 4 项 / 3级 1 项" in html
        assert metric.comparison in unescape(html)
    doc = Document(WordReportWriter().write(view, tmp_path / "审查样例水泥.docx"))
    table_text = "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert all(text in table_text for text in ("81.83 / 88.92 / 96.00", "76.67 %", "1.67 百分点"))
    assert exact_limit not in table_text
    paragraphs = "\n".join(p.text for p in doc.paragraphs)
    assert metric.comparison in paragraphs and exact_limit in paragraphs
