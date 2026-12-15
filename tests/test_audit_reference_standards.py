"""选煤、焦炭、水泥专用流程的原文边界及历史快照交叉复核。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import text

from uebench.application import coke_records, evaluation_support
from uebench.bootstrap import create_context
from uebench.domain.gb21342 import CokeAssessmentInput, CokeEnergyInput
from uebench.domain.models import EvaluationRequest, EvaluationResult, Grade, InputMode, InputValue, StandardDefinition
from uebench.infrastructure.database import EvaluationRow

from .test_gb16780_core import put, zero_request
from .test_gb29446_excel_adapter import fill


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def context(tmp_path):
    instance = create_context(tmp_path / "专用标准审计", enforce_standard_library_readiness=False)
    try:
        yield instance
    finally:
        instance.database.dispose()


def _definition(standard_id):
    return StandardDefinition.model_validate_json((ROOT / "data/definitions" / f"{standard_id}.json").read_bytes())


def _saved_json(context, evaluation_id):
    with context.database.engine.connect() as connection:
        query = text("SELECT request_json,result_json,rule_snapshot_json FROM evaluations WHERE evaluation_id=:id")
        return tuple(connection.execute(query, {"id": evaluation_id}).one())


def _forbidden(*args, **kwargs):
    pytest.fail("读取历史记录时访问了当前规则或重新运行计算器")


def test_gb29446_xlsx_thermal_coal_boundary_preserves_r2_coking_coal_record(context, tmp_path, monkeypatch):
    # 表1、表A.1：动力煤三联流程 k=0.72；625×0.72/100=4.5，恰好等于3级上限。
    standard = _definition("gb-29446-2019")
    context.standards.install(standard)
    historical = json.loads((ROOT / "tests/fixtures/gb29446_record_r2.json").read_bytes())
    request = EvaluationRequest.model_validate_json(historical["request_json"])
    old_result = EvaluationResult.model_validate_json(historical["result_json"])
    old_snapshot = StandardDefinition.model_validate_json(historical["rule_snapshot_json"])
    context.evaluations.save(request, old_result, old_snapshot)
    before = _saved_json(context, old_result.evaluation_id)

    for index, (electricity, value, grade) in enumerate((
        ("624.9999999", "4.49999999928", Grade.LEVEL_3),
        ("625", "4.5", Grade.LEVEL_3),
        ("625.0000001", "4.50000000072", Grade.NOT_QUALIFIED),
    )):
        template = context.application.create_template(tmp_path / f"边界{index}.xlsx", standard.id)
        fill(template, coal="动力煤", process="重介、跳汰、浮选联合", electricity=electricity, raw_coal="100")
        validated = context.application.validate_workbook(template)
        assert validated.valid, validated.issues
        result = context.application.evaluate_workbook(validated.import_id)
        actual, = result.results
        assert result.rule_revision == 3
        assert actual.display_values["process_factor"] == Decimal("0.72")
        assert actual.actual_value == Decimal(value)
        assert actual.grade is grade

    monkeypatch.setattr(context.evaluation_service.engine, "evaluate", _forbidden)
    monkeypatch.setattr(context.standards, "get_published", _forbidden)
    above_view = context.application.get_report_view(result.evaluation_id)
    assert "高于3级上限" in above_view.gap
    assert above_view.actual.value == "4.50000000072" and above_view.grade.value == "未达3级"
    assert above_view.actual_full_value == "4.50000000072"
    summary = next(row for row in context.application.list_ledger_evaluations()
                   if row.evaluation_id == result.evaluation_id)
    assert summary.core_result == f"{above_view.actual_full_value} {actual.unit}"
    assert summary.status == above_view.grade.value
    old_view = context.application.get_report_view(old_result.evaluation_id)
    # 已存的r2历史煤种为炼焦煤重介，560×1.12/100=6.272。
    assert old_view.saved_rule_revision == 2
    assert Decimal(old_view.actual_full_value) == Decimal("6.272")
    assert old_view.factor.value == "1.12"
    assert old_view.grade.value == "2级"
    assert _saved_json(context, old_result.evaluation_id) == before


def test_gb21342_external_energy_and_unsorted_limits_survive_as_saved(context, monkeypatch):
    # 表2的Vd=25%、Mt=10.5%均为捣固炉基准。
    # 混合时间0.25，加12×0.25=3；26年使1、3级再加5.5；干熄无3级熄焦增量。
    # L1=123.5、L2=118、L3=148.5。外属双项未计入，(200+1−3−2−1)/2+26=123.5。
    standard = _definition("gb-21342-2025")
    with ZipFile(ROOT / "tests/fixtures/standard-packages/2026.10-published.5.uebench") as archive:
        historical = StandardDefinition.model_validate_json(archive.read("definitions/gb-21342-2025-2025.json"))
    assert historical.rule_revision == 1 and historical.coke_rule_parameters is None
    context.standards.install(historical)
    legacy_request = EvaluationRequest(
        evaluation_date=date(2026, 10, 31), standard_id=historical.id, product_id="stamp-charging-coke-oven",
        input_mode=InputMode.DIRECT, inputs={
            "actual.stamp-charging-coke-oven.energy": InputValue(value="124.5", unit="kgce/t"),
            "coke.heating_fuel": InputValue(value="焦炉煤气"),
            "coke.dry_volatile_pct": InputValue(value="25", unit="%"),
            "coke.total_moisture_pct": InputValue(value="10.5", unit="%"),
            "coke.oven_age_years": InputValue(value="15", unit="年"),
            "coke.quenching_method": InputValue(value="干熄焦"),
        },
    )
    legacy_result = context.evaluation_service.engine.evaluate(historical, legacy_request)
    context.evaluations.save(legacy_request, legacy_result, historical)
    legacy_before = _saved_json(context, legacy_result.evaluation_id)
    context.standards.install(standard)
    assert context.standards.get_published(standard.id).rule_revision == 2
    energy = CokeEnergyInput("200", "1", "3", "2", "1", "2", "both_external_excluded")
    assessment = CokeAssessmentInput(energy, oven_type="stamp_charging", heating_fuel="mixed_gas",
        mixed_gas_ratio="0.25", dry_volatile_pct="25", total_moisture_pct="10.5", oven_age_years="26",
        quenching_method="dry", conventional_oven=True)
    for value, actual, grade in (
        ("199.99999998", "123.49999999", Grade.LEVEL_1),
        ("200", "123.5", Grade.LEVEL_1),
        ("200.00000002", "123.50000001", Grade.LEVEL_3),
    ):
        assessed = replace(assessment, energy=replace(energy, raw_coal_energy_kgce=value))
        request = EvaluationRequest(evaluation_date=date(2026, 11, 25), standard_id=standard.id,
                                    product_id="stamp-charging-coke-oven", input_mode=InputMode.DETAIL,
                                    inputs={}, notes="2026年10月", coke_payload=coke_records.input_payload(assessed))
        result = context.application.evaluate(request)
        best, = result.results
        assert best.actual_value == Decimal(actual)
        assert list(best.corrected_thresholds.values()) == [Decimal("123.5"), Decimal(118), Decimal("148.5")]
        assert best.grade is grade
        if value == "200":
            boundary_id = result.evaluation_id
            before = _saved_json(context, boundary_id)

    monkeypatch.setattr(context.evaluation_service.engine, "evaluate", _forbidden)
    monkeypatch.setattr(coke_records, "assess_coke", _forbidden)
    monkeypatch.setattr("uebench.application.gb21342.preview_coke", _forbidden)
    monkeypatch.setattr(context.standards, "get_published", _forbidden)
    view = context.application.get_report_view(boundary_id)
    metric, = view.lines[0].metrics
    assert view.saved_rule_revision == 2
    assert any("各级修正条件不同" in line for line in view.lines[0].calculations)
    assert metric.full_value == "123.5" and metric.grade == "1级"
    assert _saved_json(context, boundary_id) == before
    old_request, old_result, old_snapshot = context.application.get_evaluation(legacy_result.evaluation_id)
    old_metric, = old_result.results
    assert old_request.input_mode is InputMode.DIRECT
    assert old_result.rule_revision == old_snapshot.rule_revision == 1
    assert old_metric.actual_value == Decimal("124.5") and old_metric.grade is Grade.LEVEL_3
    assert old_metric.corrected_thresholds["LEVEL_3"] == Decimal(140)
    assert _saved_json(context, legacy_result.evaluation_id) == legacy_before


def test_gb16780_combined_altitude_and_ratio_boundary_preserves_pr36_record(context, monkeypatch):
    current = StandardDefinition.model_validate_json((ROOT / "data/definitions/gb-16780-2021.json").read_bytes())
    context.standards.install(current)
    monkeypatch.setattr(evaluation_support, "SUPPORTED_EVALUATION_STANDARD_IDS", frozenset({current.id}))
    base = ROOT / "tests/fixtures/gb16780/pr36-records"
    saved = {
        "request": (base / "partial_purchased-request.json").read_text(encoding="utf-8"),
        "result": (base / "partial_purchased-result.json").read_text(encoding="utf-8"),
        "snapshot": (base / "rule-snapshot.json").read_text(encoding="utf-8"),
    }
    historic_result = EvaluationResult.model_validate_json(saved["result"])
    with context.database.session() as session:
        session.add(EvaluationRow(evaluation_id=historic_result.evaluation_id, created_at=historic_result.evaluated_at,
            evaluation_date=date(2026, 11, 25), standard_id=historic_result.standard_id,
            standard_number=historic_result.standard_number, product_id=historic_result.product_id,
            request_json=saved["request"], result_json=saved["result"], rule_snapshot_json=saved["snapshot"]))

    request = zero_request()
    request.notes = "核算周期：全年"
    line = request.cement_lines[0]
    put(line, "site.altitude_m", "2000")
    put(line, "site.pressure_pa", "60795", "Pa")
    put(line, "cement.clinker_consumption_t", "1600")
    put(line, "cement.clinker_percent", "60")
    # P=0.6×101325，K=1.179−0.211×0.6=1.0524；g=1600/2000×100=80。
    # 双修正只对3级先海拔后配比，94×1.0524+1.2×5=104.9256。
    # 仅保留制备燃料一项；209851.2/2000正好等于3级阈值。
    for amount, actual, grade in (
        ("209851.199998", "104.925599999", Grade.LEVEL_3),
        ("209851.2", "104.9256", Grade.LEVEL_3),
        ("209851.200002", "104.925600001", Grade.NOT_QUALIFIED),
    ):
        put(line, "cement.preparation_fuel_kgce", amount)
        result = context.application.evaluate(request)
        metric = next(item for item in result.results if item.indicator_id == "cement.comprehensive_energy")
        assert result.rule_revision == 3
        assert metric.actual_value == Decimal(actual)
        assert list(metric.corrected_thresholds.values()) == [Decimal("85.5"), Decimal("92.75"), Decimal("104.9256")]
        assert metric.grade is grade

    monkeypatch.setattr(context.evaluation_service.engine, "evaluate", _forbidden)
    monkeypatch.setattr(context.standards, "get_published", _forbidden)
    view = context.application.get_report_view(historic_result.evaluation_id)
    history_metric = view.lines[0].metrics[0]
    assert view.saved_rule_revision == 2
    assert Decimal(history_metric.full_value) == Decimal("80.95225")
    assert history_metric.grade == "2级"
    assert [Decimal(field.value) for field in history_metric.thresholds] == [Decimal(80), Decimal(87), Decimal(94)]
    assert _saved_json(context, historic_result.evaluation_id) == tuple(saved[key] for key in ("request", "result", "snapshot"))
