"""15项产业规则、快照、Word与桌面入口的一致性。"""
import json
from decimal import localcontext
from pathlib import Path

import pytest
from docx import Document
from PySide6.QtWidgets import QApplication

from uebench.application.industry_benchmark import (
    BATCH_ONE, IndustrySnapshot, adapter_for, assess, evaluate_metric, load_rules, product_groups,
)
from uebench.domain.models import Grade, StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui.industry_benchmark import IndustryDialog

ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS = ROOT / "data" / "definitions"
EXPECTED = {"1": Grade.LEVEL_1, "2": Grade.LEVEL_2, "3": Grade.LEVEL_3, "超过限额": Grade.NOT_QUALIFIED}


def standard_for(sid):
    return StandardDefinition.model_validate_json((DEFINITIONS / (sid + ".json")).read_bytes())


@pytest.mark.parametrize("sid", sorted(BATCH_ONE))
def test_mapped_cases_and_detail_fields(sid):
    standard = standard_for(sid)
    spec, digest = load_rules(standard)
    assert len(digest) == 64 and spec["standard_id"] == sid
    rows = {r["key"]: r for r in spec["rows"]}
    assert len(rows) == len(spec["rows"])
    mapping = ROOT / "standards" / "mappings" / sid.upper().replace("GB-", "GB")
    cases = json.loads((mapping / "cases.json").read_text(encoding="utf-8"))
    assert cases
    with localcontext() as ambient:
        ambient.prec = 2
        for case in cases:
            result = evaluate_metric(rows[case["row"]], case["value"], case.get("count"))
            assert result[2] == EXPECTED[case["expected"]], case
    for row in rows.values():
        assert row["basis"] and row["reference"] and len(row["limits"]) == 3
        fields = adapter_for(sid).fields(sid, row["key"])
        assert fields and len(dict(fields)) == len(fields)


@pytest.mark.parametrize("sid", sorted(BATCH_ONE))
def test_desktop_snapshot_and_word(sid, tmp_path):
    app = QApplication.instance() or QApplication(["industry-test", "-platform", "offscreen"])
    standard = standard_for(sid)
    writer = WordReportWriter()
    dialog = IndustryDialog(standard, writer)
    try:
        dialog.product.setCurrentIndex(0)
        group = dialog.product.currentData()
        rows = dialog.groups[group]
        entries = {r["key"]: {"value": r["limits"][0], "count": str(r.get("count_base", 1))} for r in rows}
        with pytest.raises(ValueError, match="先核对"):
            assess(standard, group, entries, confirmed=False)
        record = assess(standard, group, entries, confirmed=True, organization="样例企业", period="同一统计期")
        assert set(dialog.editors) == set(entries)
        restored = IndustrySnapshot.model_validate_json(record.model_dump_json())
        assert restored == record
        assert all(r.grade == "1级" for r in restored.results)
        report = writer.write_industry(restored, tmp_path / "试算.docx")
        text = "\n".join(p.text for p in Document(report).paragraphs)
        for result in restored.results:
            assert result.metric in text and result.actual in text and result.grade in text
        assert "样例企业" in text and "同一统计期" in text
    finally:
        dialog.close()


def test_multi_metric_completeness_and_fire_count():
    standard = standard_for("gb-36888-2018")
    with pytest.raises(ValueError, match="完整"):
        assess(standard, "concrete", {"production": {"value": "0.3"}}, confirmed=True)
    metal = standard_for("gb-21351-2023")
    rows = product_groups(load_rules(metal)[0])
    forge = rows["forge-free.plain"][0]
    assert evaluate_metric(forge, "700.0000001", "2")[2] == Grade.LEVEL_2
    with pytest.raises(ValueError, match="火次"):
        evaluate_metric(forge, "700", "1.5")
    with pytest.raises(TypeError, match="浮点数"):
        evaluate_metric(forge, 700.0, "2")


@pytest.mark.parametrize(("sid", "field", "kind", "expected"), [
    ("gb-33654-2017", "type_coefficient", "detail", ["1.00", "0.95"]),
    ("gb-32032-2024", "casting", "detail", ["1", "2"]),
    ("gb-29447-2026", "purchased_core", "context", ["0", "1"]),
])
def test_discrete_process_inputs_offer_business_choices(sid, field, kind, expected):
    app = QApplication.instance() or QApplication(["industry-test", "-platform", "offscreen"])
    dialog = IndustryDialog(standard_for(sid), WordReportWriter())
    try:
        for index in range(dialog.product.count()):
            dialog.product.setCurrentIndex(index)
            for key, (_, _, _, details) in dialog.editors.items():
                inputs = details if kind == "detail" else dialog.conditions[key]
                if field in inputs:
                    editor = inputs[field]
                    assert editor.currentIndex() == -1
                    assert [editor.itemData(i) for i in range(editor.count())] == expected
                    assert all(editor.itemText(i) != value for i, value in enumerate(expected))
                    return
        pytest.fail(f"标准 {sid} 缺少工况选项 {field}")
    finally:
        dialog.close()
