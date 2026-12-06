"""试算快照按自身标准身份重开和导出。"""

from pathlib import Path

from docx import Document
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from uebench.application.industry_benchmark import IndustrySnapshot
from uebench.domain.models import StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui import industry_benchmark as desktop_trial
from uebench.ui.cement_trial import CementTrialDialog
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog

from .test_industry_desktop_flow import _button, _click, _interact_with_modal, qt_application


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def saved_trial():
    # 旧记录中的标题可以是产品简称，判级证据仍使用原存档文字。
    return IndustrySnapshot.model_validate({
        "format_version": "uebench.industry.1",
        "standard_id": "gb-36888-2018",
        "standard_number": "GB 36888—2018",
        "title": "预拌混凝土",
        "source_sha256": "a" * 64,
        "rule_revision": "old",
        "calculator_version": "industry-benchmark-v1",
        "numeric_contract_version": "v1",
        "numeric_profile_id": "historical",
        "evaluated_at": "2026-10-01",
        "organization": "",
        "period": "",
        "results": [{
            "label": "预拌混凝土",
            "metric": "生产能耗",
            "unit": "kgce/m³",
            "actual": "0.70",
            "limits": ["0.30", "0.70", "1.10"],
            "grade": "2级",
            "basis": "原有口径",
            "reference": "表1",
            "inputs": {},
        }],
    })


@pytest.fixture(params=[IndustryDialog, CementTrialDialog], ids=["industry", "cement"])
def trial_window(qt_application, request):
    dialog_type = request.param
    # 从另一标准的试算窗口重开，范围判定依赖快照身份。
    id_ = "gb-30185-2025" if dialog_type is IndustryDialog else "gb-16780-2021"
    path = ROOT / "data" / "definitions" / f"{id_}.json"
    standard = StandardDefinition.model_validate_json(path.read_bytes())
    dialog = dialog_type(standard, WordReportWriter())
    dialog.show()
    try:
        yield dialog
    finally:
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("format_version", ["uebench.industry.1", "uebench.industry.2"])
def test_legacy_snapshot_reopens_and_exports_unchanged(
    trial_window, saved_trial, tmp_path, monkeypatch, format_version,
):
    saved_trial = saved_trial.model_copy(update={"format_version": format_version})
    record = tmp_path / "historical.json"
    original = saved_trial.model_dump_json().encode("utf-8")
    record.write_bytes(original)
    report = tmp_path / "historical.docx"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(record), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(report), ""))
    monkeypatch.setattr(
        "uebench.domain.engine.EvaluationEngine.evaluate",
        lambda *_a, **_k: pytest.fail("读取或导出旧试算快照不得重算"),
    )

    def export(dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        assert dialog.record == saved_trial
        assert dialog.record.results[0].comparison is None
        _click(_button(dialog, "导出报告（Word）"))

    _interact_with_modal(_button(trial_window, "打开已保存试算"), ResultDialog, export)
    text = "\n".join(p.text for p in Document(report).paragraphs)
    assert "GB 36888—2018" in text and "0.70 kgce/m³　2级" in text and "原有口径" in text
    assert "≤" not in text
    assert record.read_bytes() == original


def test_resaving_v3_raw_snapshot_from_desktop_preserves_origin_and_inputs(
    trial_window, saved_trial, tmp_path, monkeypatch,
):
    standard = StandardDefinition.model_validate_json(
        (ROOT / "data" / "definitions" / "gb-36888-2018.json").read_bytes()
    )
    raw_inputs = {"detail": {"energy": [["10.00", "2.0"]]}}
    metric = saved_trial.results[0].model_copy(update={"basic_inputs": raw_inputs})
    legacy = saved_trial.model_copy(update={
        "format_version": "uebench.industry.3", "title": standard.title, "results": [metric],
    })
    original = tmp_path / "旧试算.json"
    original.write_text(legacy.model_dump_json(), encoding="utf-8")
    original_content = original.read_bytes()
    destination = tmp_path / "另存试算.json"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(original), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(destination), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: pytest.fail(f"{title} {message}"))

    def resave(dialog):
        assert dialog.record == legacy
        _click(_button(dialog, "保存试算记录"))

    _interact_with_modal(_button(trial_window, "打开已保存试算"), ResultDialog, resave)
    saved = IndustrySnapshot.model_validate_json(destination.read_bytes())
    assert saved.format_version == "uebench.industry.4"
    assert saved.legacy_format_version == legacy.format_version
    assert saved.build_identity is None and saved.numeric_behavior_version is None
    assert saved.results[0].basic_inputs == raw_inputs and saved.results == legacy.results
    assert original.read_bytes() == original_content


@pytest.mark.parametrize(("standard_id", "number", "title"), [
    ("gb-47834-2026", "GB 47834-2026", "晶体硅光伏组件和逆变器能效限定值及能效等级"),
    ("gb-99999-2026", "GB 99999-2026", "碳排放限额"),
    ("gb-36888-2018", "GB 47834-2026", "预拌混凝土"),
    ("gb-36888-2018", "GB 36888-2018", "光伏逆变器能效等级"),
    ("gb-36888-2018", "GB 36888-2018", "用能单位能源计量器具配备和管理通则"),
])
def test_out_of_scope_snapshot_cannot_open_or_export(
    trial_window, saved_trial, tmp_path, monkeypatch, standard_id, number, title,
):
    blocked = saved_trial.model_copy(update={
        "standard_id": standard_id, "standard_number": number, "title": title,
    })
    record = tmp_path / "excluded.json"
    record.write_text(blocked.model_dump_json(), encoding="utf-8")
    report = tmp_path / "excluded.docx"
    messages = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(record), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda _w, title, details: messages.append((title, details)))
    monkeypatch.setattr(desktop_trial, "ResultDialog", lambda *_: pytest.fail("排除项不得显示试算结果"))

    _click(_button(trial_window, "打开已保存试算"))
    assert len(messages) == 1
    assert "不属于单位产品能耗限额" in messages[0][1]
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        trial_window.writer.write_industry(blocked, report)
    assert not report.exists()
