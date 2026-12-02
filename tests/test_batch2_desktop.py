"""第二批标准的桌面直填、历史快照、Word和限值边界。"""
import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest
from docx import Document
from PySide6.QtWidgets import QApplication, QComboBox

from uebench.application.industry_benchmark import (
    BATCH_TWO, IndustrySnapshot, MetricSnapshot,
    evaluate_metric, load_rules, product_groups,
)
from uebench.domain.models import Grade, StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from uebench.application.industry_display import compact_actual

from .test_industry_benchmark import fill_trial_identity


ROOT = Path(__file__).resolve().parents[1]


def material(sid):
    definition = ROOT / "data" / "definitions" / (sid + ".json")
    standard = StandardDefinition.model_validate_json(definition.read_bytes())
    spec, _ = load_rules(standard)
    directory = ROOT / "standards" / "mappings" / sid.upper().replace("GB-", "GB")
    return standard, spec, json.loads((directory / "cases.json").read_bytes())


@pytest.mark.parametrize("sid", sorted(BATCH_TWO))
def test_source_vectors(sid):
    _, spec, cases = material(sid)
    rows = {row["key"]: row for row in spec["rows"]}
    assert len(rows) == len(spec["rows"])
    assert {case["row"] for case in cases} == set(rows)
    expected = {"1": Grade.LEVEL_1, "2": Grade.LEVEL_2, "3": Grade.LEVEL_3,
                "超过限额": Grade.NOT_QUALIFIED}
    with localcontext() as ambient:
        ambient.prec = 3
        for case in cases:
            row = rows[case["row"]]
            _, _, grade = evaluate_metric(row, case["value"], standard_id=sid,
                                          conditions=case.get("conditions", {}))
            if case["expected"] == "达到":
                assert row["criterion"] and grade != Grade.NOT_QUALIFIED
            else:
                assert grade == expected[case["expected"]], case


@pytest.mark.parametrize("sid", sorted(BATCH_TWO))
def test_desktop_snapshot_word(sid, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(["batch2", "-platform", "offscreen"])
    standard, spec, cases = material(sid)
    groups = product_groups(spec)
    group, rows = next((key, rows) for key, rows in groups.items()
                       if any(row["key"] == cases[0]["row"] for row in rows))
    writer = WordReportWriter()
    dialog = IndustryDialog(standard, writer)
    fill_trial_identity(dialog)
    observed = []
    monkeypatch.setattr(ResultDialog, "exec", lambda result: observed.append(result.record))
    try:
        dialog.product.setCurrentIndex(dialog.product.findData(group))
        for row in rows:
            key = row["key"]
            case = next(c for c in cases if c["row"] == key)
            actual, _, _, _ = dialog.editors[key]
            if shares := dialog.share_inputs[key]:
                shares.use_percent.setChecked(True)
            actual.setText(case["value"])
            for name, value in case.get("conditions", {}).items():
                editor = dialog.conditions[key][name]
                if isinstance(editor, QComboBox):
                    index = editor.findData(value)
                    assert index >= 0, (name, value)
                    editor.setCurrentIndex(index)
                else:
                    editor.setText(value)
        dialog.run()
        assert len(observed) == 1, dialog.error.text()
        result = observed[0]
        assert result.format_version == "uebench.industry.4"
        assert result.calculator_version == "industry-benchmark-v5"
        saved = IndustrySnapshot.model_validate_json(result.model_dump_json())
        assert saved == result
        paragraphs = [p.text for p in Document(writer.write_industry(saved, tmp_path / "试算.docx")).paragraphs]
        for item in saved.results:
            assert item.grade != "暂不能判定" and item.limits_text()
            assert any(item.grade in line and compact_actual(item) in line for line in paragraphs)
            assert any(item.actual in line and "判定用值" in line for line in paragraphs)
            assert any(item.limits_text() in line for line in paragraphs)
            if item.numeric_subprofile:
                assert any(item.numeric_subprofile in line for line in paragraphs)
            if item.criterion:
                assert item.grade in {"符合" + item.criterion, "未达到" + item.criterion}
    finally:
        dialog.close()


@pytest.mark.parametrize("sid", ["gb-21258-2024", "gb-45247-2025"])
def test_heating_detail_reuses_net_electricity(sid, monkeypatch):
    app = QApplication.instance() or QApplication(["batch2", "-platform", "offscreen"])
    standard, spec, cases = material(sid)
    group, rows = next((g, r) for g, r in product_groups(spec).items()
                       if g.startswith("existing.") and g.endswith(".heating"))
    dialog = IndustryDialog(standard, WordReportWriter())
    fill_trial_identity(dialog)
    observed = []
    monkeypatch.setattr(ResultDialog, "exec", lambda result: observed.append(result.record))
    try:
        dialog.product.setCurrentIndex(dialog.product.findData(group))
        for row in rows:
            key = row["key"]
            case = next(c for c in cases if c["row"] == key)
            actual, _, switch, detail = dialog.editors[key]
            for name, value in case["conditions"].items():
                editor = dialog.conditions[key][name]
                if isinstance(editor, QComboBox):
                    editor.setCurrentIndex(editor.findData(value))
                else:
                    editor.setText(value)
            if key.endswith(".power"):
                assert "output" not in detail
                switch.setChecked(True)
                detail["allocated_coal"].setText("250")
            else:
                actual.setText(case["value"])
        dialog.run()
        assert observed, dialog.error.text()
        assert all(item.grade != "暂不能判定" for item in observed[0].results)
        power = next(item for item in observed[0].results if item.metric.startswith("供电"))
        net = Decimal(power.inputs["同统计期净供电量（kW·h）"])
        scale = Decimal(1000 if sid == "gb-45247-2025" else 1)
        assert net == Decimal(dialog.conditions[rows[0]["key"]]["outgoing"].text()) * scale
        assert Decimal(power.actual) == 250000 / net
        assert power.numeric_subprofile == "ECQUOTA_POWER_DECIMAL_EXP_V1"
    finally:
        dialog.close()


def test_report_displays_ordinary_decimal_without_rounding():
    item = MetricSnapshot(label="炭黑", metric="单位产品综合能耗", unit="kgce/t",
                          actual="1.65E+3", limits=["1650", "1800", "2000"],
                          grade="1级", basis="炭黑", reference="表2", inputs={})
    assert item.actual == "1.65E+3" and item.actual_text == "1650"
    assert item.model_copy(update={"actual": "1650.00000001"}).actual_text == "1650.00000001"
    assert item.model_copy(update={"actual": "1E+900000"}).actual_text == "1E+900000"
    assert item.model_copy(update={"actual": "—"}).actual_text == "—"
