"""15项产业规则、快照、Word与桌面入口的一致性。"""
import json
from decimal import localcontext
from pathlib import Path

import pytest
from docx import Document
from PySide6.QtWidgets import QApplication, QLabel

from uebench.application.industry_benchmark import (
    BATCH_ONE, BATCH_TWO, STANDARDS, IndustrySnapshot, adapter_for, assess, evaluate_metric, load_rules, product_groups,
)
from uebench.domain.models import Grade, StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog

ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS = ROOT / "data" / "definitions"
EXPECTED = {"1": Grade.LEVEL_1, "2": Grade.LEVEL_2, "3": Grade.LEVEL_3, "超过限额": Grade.NOT_QUALIFIED}


def standard_for(sid):
    return StandardDefinition.model_validate_json((DEFINITIONS / (sid + ".json")).read_bytes())


def fill_trial_identity(dialog):
    dialog.organization.setText("试算企业")
    dialog.period.setText("2025年")


def test_registry_covers_every_candidate_and_preserves_pilot_adapter():
    assert STANDARDS == {path.stem for path in (DEFINITIONS / "candidates").glob("*.json")}
    assert len(STANDARDS) == 62
    assert len(BATCH_ONE) == len(BATCH_TWO) == 15
    assert BATCH_ONE.isdisjoint(BATCH_TWO)
    for standard_id in STANDARDS:
        adapter = adapter_for(standard_id)
        assert callable(adapter.fields) and callable(adapter.calculate)
    assert adapter_for("gb-30185-2025").__name__ == "uebench.domain.gb30185"
    with pytest.raises(ValueError, match="未知能耗限额标准"):
        adapter_for("gb-00000-2026")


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
        assert restored.calculation_id is not None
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


def test_product_search_filters_choices_without_losing_current_fields():
    app = QApplication.instance() or QApplication(["industry-test", "-platform", "offscreen"])
    dialog = IndustryDialog(standard_for("gb-21351-2023"), None)
    try:
        original = dialog.product.count()
        assert original == 284
        dialog.search.setText("热轧")
        assert 0 < dialog.product.count() < original
        assert all("热轧" in dialog.product.itemText(i) for i in range(dialog.product.count()))
        dialog.product.setCurrentIndex(0)
        group = dialog.product.currentData()
        editor = next(iter(dialog.editors.values()))[0]
        editor.setText("96")
        dialog.search.setText("不存在的档位")
        assert dialog.product.count() == 0
        dialog.search.clear()
        assert dialog.product.currentData() == group
        assert next(iter(dialog.editors.values()))[0] is editor and editor.text() == "96"
    finally:
        dialog.close()


def test_new_trial_requires_identity_and_protects_unstored_inputs(monkeypatch):
    app = QApplication.instance() or QApplication(["industry-test", "-platform", "offscreen"])
    dialog = IndustryDialog(standard_for("gb-21341-2022"), None)
    dialog.product.setCurrentIndex(dialog.product.findData("ferrosilicon"))
    actual = dialog.editors["ferrosilicon-electricity"][0]
    actual.setText("八千五百")
    dialog.show()
    app.processEvents()
    try:
        dialog.run()
        assert "企业名称" in dialog.error.text()
        dialog.organization.setText("示例铁合金厂")
        dialog.period.setText("2025-13")
        dialog.run()
        assert "有效统计期" in dialog.error.text()
        fill_trial_identity(dialog)
        dialog.run()
        assert "另有 1 处待完善" in dialog.error.text()
        assert "8500" in actual.error_label.text()
        assert actual.hasFocus()
        assert any("1级 ≤8050" in label.text() for label in dialog.findChildren(QLabel))

        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: False)
        dialog.close()
        assert dialog.isVisible()
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
    finally:
        dialog.hide()
        dialog.close()


def test_legacy_sulfur_net_value_guidance_and_grade(monkeypatch):
    app = QApplication.instance() or QApplication(["industry-test", "-platform", "offscreen"])
    dialog = IndustryDialog(standard_for("gb-29141-2012"), None)
    fill_trial_identity(dialog)
    dialog.product.setCurrentIndex(dialog.product.findData("sulfur-1"))
    assert any("负值表示实际输出大于输入" in label.text() for label in dialog.findChildren(QLabel))
    dialog.editors["sulfur-1-energy"][0].setText("-120")
    dialog.editors["sulfur-1-electricity"][0].setText("84")
    observed = []
    monkeypatch.setattr(ResultDialog, "exec", lambda result: observed.append(result.record))
    dialog.run()
    assert observed and observed[0].results[0].grade == "符合限定值"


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
