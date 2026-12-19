"""焦炭正式记录、历史快照和同源报告。"""
from dataclasses import replace
from datetime import date
from pathlib import Path
import json
import pytest

from uebench.application.coke_records import input_payload, calculate_record, require_complete
from uebench.domain.models import StandardDefinition, EvaluationRequest, InputMode, Grade
from uebench.domain.gb21342 import CokeAssessmentInput, CokeEnergyInput

from .support.numeric_trace import assert_formal_numeric_trace

ROOT = Path(__file__).resolve().parents[1]


def sample():
    assessment = CokeAssessmentInput(CokeEnergyInput("111","0","0","0","0","1","included_or_not_external"),
        oven_type="top_charging",heating_fuel="coke_oven_gas",dry_volatile_pct="23",total_moisture_pct="10",
        oven_age_years="20",quenching_method="mixed",conventional_oven=True)
    request = EvaluationRequest(evaluation_date=date(2026,11,17),standard_id="gb-21342-2025",
        product_id="top-charging-coke-oven",input_mode=InputMode.DETAIL,inputs={},
        coke_payload=input_payload(assessment),organization_name="合成焦炭验收对象",notes="2026年10月（合成数据）")
    snapshot = StandardDefinition.model_validate_json((ROOT / "data/definitions/gb-21342-2025.json").read_text(encoding="utf-8"))
    return request,snapshot


def test_legacy_readback_tool_checks_real_record_and_restores_calculators(tmp_path):
    import sqlite3
    from tools.check_coke_legacy_readback import verify
    from uebench.application import coke_records, gb21342
    from uebench.infrastructure.repositories import SqlEvaluationRepository
    from .test_persistence import setup_database

    paths, database, audit = setup_database(tmp_path)
    request, snapshot = sample()
    result = calculate_record(request, snapshot)
    SqlEvaluationRepository(database, audit).save(request, result, snapshot)
    original = gb21342.preview_coke, coke_records.assess_coke
    report = verify(paths.database)
    assert report["raw_json_unchanged"] and report["count"] == 1
    assert report["records"][0]["report_built"]
    assert (gb21342.preview_coke, coke_records.assess_coke) == original
    with pytest.raises(sqlite3.OperationalError):
        verify(tmp_path / "missing.sqlite3")
    assert (gb21342.preview_coke, coke_records.assess_coke) == original


def test_high_grade_allows_unknown_lower_and_old_rule_rejected():
    request,snapshot = sample()
    result = calculate_record(request,snapshot)
    require_complete(request,result,snapshot)
    assert result.results[0].grade is Grade.LEVEL_1
    assert "LEVEL_3" not in result.results[0].corrected_thresholds
    snapshot.rule_revision=1
    with pytest.raises(ValueError,match="旧r1"):
        calculate_record(request,snapshot)


@pytest.mark.parametrize("fuel, ratio, expected", [
    ("coke_oven_gas", None, "不适用"),
    ("mixed_gas", "0.25", "0.25"),
])
def test_word_mixed_gas_ratio_uses_saved_fuel(fuel, ratio, expected, tmp_path):
    from docx import Document
    from uebench.application.reporting import build_report_view
    from uebench.infrastructure.word_report import WordReportWriter

    request, snapshot = sample()
    request.coke_payload["assessment"].update(heating_fuel=fuel, mixed_gas_ratio=ratio)
    result = calculate_record(request, snapshot)
    view = build_report_view(request, result, snapshot)
    path = WordReportWriter().write(view, tmp_path / "coke.docx")
    from docx.shared import Pt

    document = Document(path)
    assert not any(paragraph.style.name == "Normal" and not paragraph.text for paragraph in document.paragraphs)
    assert document.tables[0].cell(0, 0).paragraphs[0].paragraph_format.space_after == Pt(1)
    basis = next(paragraph for paragraph in document.paragraphs if paragraph.text.startswith("实际能耗："))
    assert basis.paragraph_format.keep_with_next is True
    values = []
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text for cell in row.cells]
            if "混合煤气使用时间比例" in cells:
                values.append(cells[cells.index("混合煤气使用时间比例") + 1])
    assert values == [expected]


def test_word_explains_equal_corrected_limits_and_lists_each_grade(tmp_path):
    from docx import Document
    from uebench.application.reporting import build_report_view
    from uebench.infrastructure.word_report import WordReportWriter

    request, snapshot = sample()
    request.coke_payload["assessment"].update(oven_age_years="15", quenching_method="dry")
    result = calculate_record(request, snapshot)
    view = build_report_view(request, result, snapshot)
    path = WordReportWriter().write(view, tmp_path / "焦炭限额.docx")
    document = Document(path)
    limit_table = next(table for table in document.tables if table.cell(0, 0).text == "等级限额")
    assert [row.cells[0].text for row in limit_table.rows[1:]] == ["1级", "2级", "3级"]
    assert limit_table.cell(1, 2).text == limit_table.cell(2, 2).text
    assert any("1级与2级限额相同" in paragraph.text for paragraph in document.paragraphs)


def test_stale_identity_and_incomplete_rejected():
    request,snapshot = sample()
    result = calculate_record(request,snapshot)
    request.coke_payload["assessment"]["energy"]["raw_coal_energy_kgce"] = "113"
    with pytest.raises(ValueError,match="不一致"):
        require_complete(request,result,snapshot)
    result = calculate_record(request,snapshot)
    with pytest.raises(ValueError,match="未完整判级"):
        require_complete(request,result,snapshot)
    request.coke_payload["assessment"]["energy"]["raw_coal_energy_kgce"] = True
    with pytest.raises(ValueError):
        calculate_record(request,snapshot)


@pytest.mark.parametrize("field,value",[("calculator_version","legacy-r1"),("numeric_behavior_version","unknown"),
                                      ("numeric_profile_id","other"),("standard_number","GB0000")])
def test_record_version_mismatch_rejected(field,value):
    request,snapshot = sample()
    result = calculate_record(request,snapshot)
    setattr(result,field,value)
    with pytest.raises(ValueError,match="不一致"):
        require_complete(request,result,snapshot)


@pytest.mark.parametrize("payload",[{}, {"version":"gb21342-record-v1"},
                                    {"version":"gb21342-record-v1","assessment":True}])
def test_malformed_payload_is_readable_error(payload):
    request,snapshot = sample()
    request.coke_payload=payload
    with pytest.raises(ValueError,match="载荷"):
        calculate_record(request,snapshot)


def test_sql_readback_report_no_recalculate_and_rollback(tmp_path, monkeypatch):
    from tests.support.contexts import create_isolated_context
    from uebench.application import coke_records
    from uebench.application.reporting import build_report_view
    from uebench.infrastructure.database import EvaluationRow
    from uuid import UUID
    monkeypatch.setattr("uebench.application.standard_modules.gb21342.uuid4",
                        lambda: UUID("4582c6c9-a364-419c-b5cf-c0015acf06a5"))
    request,snapshot = sample()
    context = create_isolated_context(tmp_path / "isolated")
    context.standards.install(snapshot)
    result = context.application.evaluate(request)
    assert context.evaluations.count() == 1
    with context.database.session() as session:
        row = session.get(EvaluationRow,result.evaluation_id)
        original = (row.request_json,row.result_json,row.rule_snapshot_json)
    def fail(*args,**kwargs):
        raise AssertionError("历史不得重算")
    monkeypatch.setattr("uebench.application.gb21342.preview_coke", fail)
    monkeypatch.setattr(coke_records,"assess_coke",fail)
    loaded = context.application.get_evaluation(result.evaluation_id)
    assert loaded is not None
    assert_formal_numeric_trace(result, loaded[1], loaded[2])
    view = build_report_view(*loaded)
    assert view.lines[0].metrics[0].grade == "1级"
    assert view.lines[0].metrics[0].thresholds[2].value == "待确定"
    assert "ECQ-STD-GB21342-001" not in str(view)
    assert "最高级别" not in str(view)
    with context.database.session() as session:
        row = session.get(EvaluationRow,result.evaluation_id)
        assert original == (row.request_json,row.result_json,row.rule_snapshot_json)
    context.database.dispose()


def test_audit_failure_rolls_back_record(tmp_path, monkeypatch):
    from tests.support.contexts import create_isolated_context
    request,snapshot = sample()
    result = calculate_record(request,snapshot)
    context = create_isolated_context(tmp_path / "isolated")
    def fail(*args,**kwargs):
        raise RuntimeError("合成审计写失败")
    monkeypatch.setattr(context.audit,"append",fail)
    with pytest.raises(RuntimeError,match="审计"):
        context.evaluations.save(request,result,snapshot)
    assert context.evaluations.count() == 0
    context.database.dispose()


def flow_sample(energy_id="electricity", quantity="1000", unit="kWh", dry_output="2"):
    from uebench.domain.coke_flows import CokeFlow, aggregate_flows, COMPONENTS
    from uebench.application.coke_records import decode_input
    request, snapshot = sample()
    flows = aggregate_flows([CokeFlow("raw-1", COMPONENTS[1], energy_id, quantity, unit)], zero_components=[k for k in COMPONENTS if k != COMPONENTS[1]])
    assessment = replace(decode_input(request.coke_payload), energy=flows.energy_input(dry_output, "included_or_not_external"))
    request.coke_payload = input_payload(assessment, flow_result=flows)
    return request, snapshot


def test_flows_record_saved_readback_and_report(tmp_path, monkeypatch):
    from uebench.bootstrap import create_context
    from uebench.application import evaluation_support, coke_records
    request, snapshot = flow_sample()
    context = create_context(tmp_path / "flows", enforce_standard_library_readiness=False)
    context.standards.install(snapshot)
    monkeypatch.setattr(evaluation_support, "SUPPORTED_EVALUATION_STANDARD_IDS", frozenset({snapshot.id}))
    try:
        result = context.application.evaluate(request)
        monkeypatch.setattr("uebench.application.gb21342.preview_coke", lambda *_: pytest.fail("历史不得重算"))
        monkeypatch.setattr(coke_records, "assess_coke", lambda *a, **k: pytest.fail("历史不得重算"))
        loaded = context.application.get_evaluation(result.evaluation_id)
        assert loaded[0].coke_payload == request.coke_payload
        view = context.application.get_report_view(result.evaluation_id)
        assert "表A.2" in str(view) and "0.1229" in str(view)
        target = tmp_path / "flows.docx"
        context.application.export_word_report(result.evaluation_id, target)
        assert target.is_file()
        assert context.application.query_evaluations().items[0].period == request.notes
    finally:
        context.database.dispose()


def test_legacy_flow_report_reads_cross_unit_basis_without_current_rules(monkeypatch):
    from hashlib import sha256
    from uebench.application import coke_records
    from uebench.application.coke_reporting import build_coke_report_view
    from uebench.domain import coke_flows

    request, snapshot = flow_sample("electricity", "1", "MWh")
    result = calculate_record(request, snapshot)
    version, calculator, rule, _, source = next(
        identity for identity in coke_records.READABLE_IDENTITIES if identity[0] == "gb21342-record-v1"
    )
    request.coke_payload["version"] = version
    flows = request.coke_payload["flows"]
    flows["version"] = "gb21342-flows-unpublished-v1"
    flows["rows"][0].pop("conversion_trace")
    snapshot.coke_rule_parameters = None
    snapshot.corrections = [f"gb21342-calculator-adoption:{calculator}:{rule}:{source}"]
    result.rule_snapshot_sha256 = snapshot.snapshot_sha256()
    result.calculator_version = calculator
    payload = result.coke_payload
    payload.pop("rule_parameters_sha256")
    payload["version"] = version
    payload["assessment"].update(calculator_version=calculator, rule_revision=rule)
    raw_request = json.dumps(request.coke_payload, sort_keys=True, ensure_ascii=False)
    payload["input_sha256"] = sha256(raw_request.encode()).hexdigest()

    def forbidden(*args, **kwargs):
        pytest.fail("历史报告不得依赖当前计算器或换算参数")

    monkeypatch.setattr(coke_flows, "aggregate_flows", forbidden)
    monkeypatch.setattr(coke_flows, "verified_flow_reference_payload", forbidden)
    monkeypatch.setattr(coke_records, "assess_coke", forbidden)
    view = build_coke_report_view(request, result, snapshot)
    assert any(
        field.value == "1 MWh × (1000 kWh/MWh) × 0.1229 kgce/kWh = 122.9000 kgce"
        for field in view.lines[0].inputs
    )


@pytest.mark.parametrize("change", ["quantity", "coefficient", "source", "total", "assessment", "version"])
def test_flows_record_tamper_rejected(change):
    request, snapshot = flow_sample()
    flows = request.coke_payload["flows"]
    if change == "quantity":
        flows["rows"][0]["flow"]["quantity"] = "112"
    elif change == "coefficient":
        flows["rows"][0]["coefficient"] = "2"
    elif change == "source":
        flows["rows"][0]["coefficient_source"] = "伪造来源"
    elif change == "total":
        flows["totals"]["raw_coal_energy_kgce"] = "112"
    elif change == "version":
        flows["version"] = "unknown"
    else:
        request.coke_payload["assessment"]["energy"]["raw_coal_energy_kgce"] = "112"
    with pytest.raises(ValueError, match="不一致"):
        calculate_record(request, snapshot)


def test_saved_v2_survives_current_version_upgrade_and_write_stays_strict(tmp_path, monkeypatch):
    from uebench.bootstrap import create_context
    from uebench.application import coke_records
    request, snapshot = sample()
    result = calculate_record(request, snapshot)
    context = create_context(tmp_path / "historical", enforce_standard_library_readiness=False)
    context.evaluations.save(request, result, snapshot)
    context.database.dispose()
    monkeypatch.setattr(coke_records, "PAYLOAD_VERSION", "future-record-v2")
    monkeypatch.setattr(coke_records, "ASSESSMENT_CALCULATOR_VERSION", "future-v2")
    monkeypatch.setattr(coke_records, "ASSESSMENT_RULE_REVISION", "future-rule-v2")
    monkeypatch.setattr(coke_records, "ASSESSMENT_NUMERIC_BEHAVIOR_VERSION", "future-numeric-v2")
    monkeypatch.setattr(coke_records, "ADOPTION_MARKER", "gb21342-calculator-adoption:future-v2:future-rule-v2:"+snapshot.source_sha256)
    monkeypatch.setattr("uebench.application.gb21342.preview_coke", lambda *_: pytest.fail("历史不得重算"))
    monkeypatch.setattr(coke_records, "assess_coke", lambda *a, **k: pytest.fail("历史不得重算"))
    context = create_context(tmp_path / "historical", enforce_standard_library_readiness=False)
    try:
        view = context.application.get_report_view(result.evaluation_id)
        assert view.lines[0].metrics[0].grade == "1级"
        with pytest.raises(ValueError):
            coke_records.calculate_record(request, snapshot)
        with pytest.raises(ValueError):
            coke_records.require_complete(request, result, snapshot)
    finally:
        context.database.dispose()


@pytest.mark.parametrize("change", ["calculator", "rule", "numeric", "source", "payload", "marker"])
def test_historical_unknown_or_mismatched_identity_rejected(change):
    request, snapshot = sample()
    result = calculate_record(request, snapshot)
    if change == "calculator":
        result.calculator_version = "future-v9"
        result.coke_payload["assessment"]["calculator_version"] = "future-v9"
    elif change == "rule":
        result.coke_payload["assessment"]["rule_revision"] = "unknown-rule"
    elif change == "numeric":
        result.numeric_behavior_version = "unknown-numeric"
        result.coke_payload["assessment"]["numeric_behavior_version"] = "unknown-numeric"
    elif change == "source":
        snapshot.source_sha256 = "f"*64
    elif change == "payload":
        result.coke_payload["version"] = "unknown-payload"
    else:
        snapshot.corrections = ["gb21342-calculator-adoption:unknown:unknown:"+snapshot.source_sha256]
    with pytest.raises(ValueError):
        require_complete(request, result, snapshot, historical=True)


@pytest.mark.parametrize(("energy_id", "quantity", "unit", "equation"), [
    ("electricity", "1000", "kWh", "1000 kWh × 0.1229 kgce/kWh = 122.9000 kgce"),
    ("electricity", "1", "MWh", "1 MWh × (1000 kWh/MWh) × 0.1229 kgce/kWh = 122.9000 kgce"),
    ("dry_clean_coal", "1", "t", "1 t × (1000 kg/t) × 1.0143 kgce/kg = 1014.3000 kgce"),
    ("heat", "1", "GJ", "1 GJ × (1000 MJ/GJ) × 0.03412 kgce/MJ = 34.12000 kgce"),
])
def test_desktop_coke_record_two_tabs_and_real_word_export(tmp_path, monkeypatch, energy_id, quantity, unit, equation):
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from uebench.bootstrap import create_context
    from uebench.ui.main_window import MainWindow
    from uebench.application import coke_records
    from docx import Document
    app = QApplication.instance() or QApplication([])
    request, snapshot = flow_sample(energy_id, quantity, unit, dry_output="20")
    result = calculate_record(request, snapshot)
    context = create_context(tmp_path / "desktop", enforce_standard_library_readiness=False)
    context.evaluations.save(request, result, snapshot)
    monkeypatch.setattr("uebench.application.gb21342.preview_coke", lambda *_: pytest.fail("历史不得重算"))
    monkeypatch.setattr(coke_records, "assess_coke", lambda *a, **k: pytest.fail("历史不得重算"))
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.Ok)
    target = tmp_path / "焦炭.docx"
    filenames = []
    def dialog(*args, **kwargs):
        filenames.append(args[2])
        return str(target), "Word"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)
    win = MainWindow(context.desktop)
    try:
        win.view_record(result.evaluation_id)
        detail = win.record_detail_page
        assert detail.export_button.isEnabled()
        assert detail.tabs.count() == 2
        assert "1级" in detail.result_content.toPlainText()
        text = detail.input_content.toPlainText()
        assert "原料煤携带有效能量" in text and "统计期" in detail.result_content.toPlainText()
        assert equation in text
        detail.export_button.click()
        assert len(filenames) == 1
        assert filenames[0].startswith("DJ-")
        assert result.standard_number in filenames[0] and filenames[0].endswith(".docx")
        document = Document(target)
        content = "\n".join(p.text for p in document.paragraphs) + str([[c.text for c in row.cells] for t in document.tables for row in t.rows])
        assert "焦炭能耗对标报告" in content and "原料煤携带有效能量" in content
        assert equation in content
    finally:
        win.close()
        context.database.dispose()
