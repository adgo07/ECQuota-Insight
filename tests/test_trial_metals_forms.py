"""复核煤炭、电力及金属标准的试算字段和条件分支。"""

import os
from decimal import Decimal
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from uebench.application.industry_benchmark import (
    COAL, METALS, POWER_METALS, adapter_for, context_fields, load_rules, product_groups,
)
from uebench.application.remaining_standards import METALS as REMAINING_METALS
from uebench.domain.models import StandardDefinition
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog


ROOT = Path(__file__).resolve().parents[1]


def _standard(sid):
    filename = f"{sid}.json"
    path = ROOT / "data/definitions" / filename
    if not path.is_file():
        path = ROOT / "src/uebench/resources/edition_catalogue" / filename
    return StandardDefinition.model_validate_json(path.read_bytes())


@pytest.mark.parametrize("sid", sorted(COAL | METALS | POWER_METALS | REMAINING_METALS))
def test_every_trial_group_has_consistent_editor_rules(sid):
    adapter = adapter_for(sid)
    groups = product_groups(load_rules(_standard(sid))[0])
    for group, rows in groups.items():
        detail_occurrences = {}
        for row in rows:
            key = row["key"]
            detail = adapter.fields(sid, key)
            context = context_fields(adapter, sid, key)
            for kind, fields in (("detail", detail), ("context", context)):
                assert len(dict(fields)) == len(fields), (sid, key)
                for field, _ in fields:
                    rules = adapter.field_rules(sid, key, field, kind)
                    assert "required" in rules
                    for bound in ("minimum", "maximum"):
                        if bound in rules:
                            assert isinstance(rules[bound], Decimal)
                    dependencies = getattr(adapter, "field_dependencies", lambda *_: ())
                    assert all(source in dict(detail + context) for source, _, _ in dependencies(sid, key, field, kind))
                    if kind == "detail":
                        detail_occurrences.setdefault(field, []).append(rules)
            bindings = getattr(adapter, "detail_from_conditions", lambda *_: {})(sid, key)
            for field, (sources, scale) in bindings.items():
                assert field in dict(detail)
                assert isinstance(scale, Decimal)
                assert all(source in dict(context) for source in ((sources,) if isinstance(sources, str) else sources))
        shared_fields = getattr(adapter, "shared_fields", lambda *_: ())(sid, group)
        for key in shared_fields:
            rules = detail_occurrences[key]
            assert len(rules) == len(rows) and all(rule == rules[0] for rule in rules)


@pytest.fixture(scope="module")
def qt_application():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def trial(qt_application, monkeypatch):
    from .test_industry_benchmark import fill_trial_identity

    records = []
    dialogs = []
    monkeypatch.setattr(ResultDialog, "exec", lambda dialog: records.append(dialog.record))
    monkeypatch.setattr(IndustryDialog, "confirm_discard", lambda *_: True)

    def open_dialog(sid, group):
        dialog = IndustryDialog(_standard(sid), None)
        fill_trial_identity(dialog)
        dialogs.append(dialog)
        dialog.product.setCurrentIndex(dialog.product.findData(group))
        dialog.show()
        qt_application.processEvents()
        return dialog

    yield open_dialog, records
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_activated_carbon_output_modes_submit_only_selected_fields(trial):
    open_dialog, records = trial
    key = "columnar-with-feedstock"
    dialog = open_dialog("gb-29995-2024", key)
    _, _, detailed, detail = dialog.editors[key]
    detailed.setChecked(True)
    assert detail["output"].feedback_widget.isHidden() and detail["spec_07"].feedback_widget.isHidden()
    detail["net"].setText("1000")
    dialog.run()
    assert "产量填报方式" in dialog.error.text()
    selection, _ = dialog.detail_variants[key]
    selection.setCurrentIndex(0)
    detail["output"].setText("10")
    dialog.run()
    assert Decimal(records[-1].results[0].actual) == 100
    selection.setCurrentIndex(1)
    assert detail["output"].feedback_widget.isHidden()
    detail["spec_07"].setText("20")
    dialog.run()
    assert Decimal(records[-1].results[0].actual) == 50


@pytest.mark.parametrize("group", ["sponge-mixed", "ingot-mixed"])
def test_mixed_titanium_uses_both_condition_quantities_in_detail(trial, group):
    open_dialog, records = trial
    dialog = open_dialog("gb-29448-2022", group)
    _, _, detailed, detail = dialog.editors[group]
    detailed.setChecked(True)
    assert "output" not in detail
    detail["energy"].setText("6400")
    detail["export"].setText("100")
    dialog.conditions[group]["output_base"].setText("2")
    dialog.run()
    assert dialog.conditions[group]["output_other"].accessibleName() in dialog.error.text()
    dialog.conditions[group]["output_other"].setText("1")
    dialog.run()
    assert Decimal(records[-1].results[0].actual) == 2100


def test_power_form_follows_cooling_and_validates_extractions_individually(trial):
    open_dialog, _ = trial
    row = "existing.f-300.heating.power"
    dialog = open_dialog("gb-45247-2025", "existing.f-300.heating")
    fields = dialog.conditions[row]
    cooling, lift, pump, tower, extractions = (
        fields[key] for key in ("cooling", "lift", "pump", "tower", "extractions")
    )
    assert lift.feedback_widget.isHidden() and tower.feedback_widget.isHidden()
    cooling.setCurrentIndex(cooling.findData("1"))
    assert not lift.feedback_widget.isHidden() and pump.feedback_widget.isHidden()
    lift.setText("10.0001")
    assert not pump.feedback_widget.isHidden()
    cooling.setCurrentIndex(cooling.findData("2"))
    assert lift.feedback_widget.isHidden() and pump.feedback_widget.isHidden()
    assert not tower.feedback_widget.isHidden()
    extractions.setText("3:50;9:1")
    assert not extractions.error_label.text()
    extractions.setText("3:50;9.01:1")
    assert "第 2 个抽汽点绝压" in extractions.error_label.text()
    _, _, _, detail = dialog.editors[row]
    assert "output" not in detail


def test_ferrosilicon_batches_flow_to_saved_report(trial, tmp_path):
    from docx import Document
    from uebench.application.industry_benchmark import IndustrySnapshot
    from uebench.infrastructure.word_report import WordReportWriter
    from uebench.ui.industry_benchmark import record_filename

    open_dialog, records = trial
    dialog = open_dialog("gb-21341-2022", "ferrosilicon")
    dialog.copy_materials.click()
    materials = QApplication.clipboard().text()
    assert "实际硅含量（%）" in materials and "冶炼电耗（kWh）" in materials
    dialog.organization.setText("示例合金厂")
    dialog.period.setText("2026/11")
    _, _, switch, detail = dialog.editors["ferrosilicon-electricity"]
    switch.setChecked(True)
    batch = dialog.basic_controls[detail["composition"]]
    batch.apply_rows([["76", "10000"], ["72", "30000"]])
    assert detail["output"].isReadOnly() and detail["output"].text() == "40000"
    detail["actual"].setText("文字")
    assert detail["actual"].error_label.text()
    detail["actual"].setText("292000000")
    detail["ore"].setText("98")
    dialog.run()
    assert records[-1].results[1].grade == "暂不能判定"
    _, _, energy_switch, energy_detail = dialog.editors["ferrosilicon-comprehensive"]
    energy_switch.setChecked(True)
    for name, value in {"smelt": "35000000", "carbon": "25000000", "power": "1000000", "recovery": "1000000"}.items():
        energy_detail[name].setText(value)
    dialog.run()
    record = IndustrySnapshot.model_validate_json(records[-1].saved_json())
    assert record.numeric_behavior_version == "industry-benchmark-full-value-v3"
    electricity, energy = record.results
    assert electricity.grade == "1级" and Decimal(electricity.actual) == Decimal("7500.000000000000000000000001")
    assert energy.grade == "1级"
    assert energy.basic_inputs["detail"]["composition"] == electricity.basic_inputs["detail"]["composition"]
    assert "40000 × 73 ÷ 75 = 38933.333" in electricity.inputs["合格基准产量"]
    path = tmp_path / record_filename(record, "docx")
    assert path.name.startswith("SS-") and path.name.endswith("-示例合金厂-GB 21341-2022-2026-11.docx")
    document = Document(WordReportWriter().write_industry(record, path, include_trace=False))
    assert not any("试算追溯" in p.text for p in document.paragraphs)
    assert not document.tables
    assert all("38933.333" not in p.text and "7500.0000000" not in p.text for p in document.paragraphs)
    document = Document(WordReportWriter().write_industry(record, path, include_trace=True))
    cells = "\n".join(c.text for t in document.tables for row in t.rows for c in row.cells)
    assert all(text in cells for text in ("10000", "30000", "292000000"))
    assert len(document.tables) == 2 and cells.splitlines().count("30000") == 1
    paragraphs = "\n".join(p.text for p in document.paragraphs)
    assert "2 项指标均为1级" in paragraphs and "38933.333" in paragraphs and "指标计算式" in paragraphs
