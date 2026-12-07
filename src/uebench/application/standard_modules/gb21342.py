"""GB 21342—2025 焦炭正式计算及版本化结果。"""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from uebench.application import coke_records
from uebench.application.standard_record_operations import StandardRecordOperations
from uebench.domain.coke_rules import parse_rule_parameters
from uebench.domain.models import (
    CalculationStep, EvaluationRequest, EvaluationResult, IndicatorResult, StandardDefinition,
)


STANDARD_ID = coke_records.STANDARD_ID
MODE = "formal"


def calculate_record(request: EvaluationRequest, snapshot: StandardDefinition) -> EvaluationResult:
    assessment = coke_records.require_binding(request, snapshot)
    parameters = parse_rule_parameters(snapshot.coke_rule_parameters)
    result = coke_records.assess_coke(assessment, rule_parameters=parameters)
    product = next(p for p in snapshot.products if p.id == request.product_id)
    payload = {
        "version": coke_records.PAYLOAD_VERSION,
        "rule_parameters_sha256": parameters.sha256,
        "assessment": coke_records.json_data(asdict(result)),
        "input_sha256": hashlib.sha256(
            json.dumps(request.coke_payload, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest(),
    }
    display_values = {"actual_energy": result.energy.actual_energy_kgce_per_t}
    if result.energy.adjustment_kgce_per_t is not None:
        display_values["external_adjustment"] = result.energy.adjustment_kgce_per_t
    indicator = IndicatorResult(
        indicator_id=request.product_id + ".energy",
        indicator_name="焦炭单位产品能耗",
        actual_value=result.energy.evaluation_energy_kgce_per_t,
        unit="kgce/t",
        grade=result.grade,
        base_thresholds={v.grade.value: v.base_threshold for v in result.levels if v.base_threshold is not None},
        corrected_thresholds={v.grade.value: v.threshold for v in result.levels if v.threshold is not None},
        display_values=display_values,
        calculation_trace=[
            CalculationStep(sequence=step.sequence, label=step.label, operation="coke",
                            expression=step.expression, value=step.value, unit=step.unit)
            for step in result.calculation_trace
        ],
        warnings=list(result.warnings),
    )
    return EvaluationResult(
        evaluation_id=str(uuid4()),
        evaluated_at=datetime.now(timezone.utc),
        standard_id=snapshot.id,
        standard_number=snapshot.number,
        standard_title=snapshot.title,
        standard_version=snapshot.version,
        standard_family_id=snapshot.standard_family_id,
        rule_revision=snapshot.rule_revision,
        product_id=product.id,
        product_name=product.name,
        numeric_contract_version=result.numeric_contract_version,
        numeric_profile_id=result.numeric_profile_id,
        calculator_version=result.calculator_version,
        numeric_behavior_version=result.numeric_behavior_version,
        rule_snapshot_sha256=snapshot.snapshot_sha256(),
        results=[indicator],
        coke_payload=payload,
        warnings=list(result.warnings),
    )


def _validate_record(request, result, snapshot):
    if result.results[0].grade not in coke_records.COMPLETE_GRADES:
        raise coke_records.IncompleteCokeEvaluationError(
            "预览完成，暂未形成可保存的等级，尚未生成对标记录。",
            preview_result=result,
            rule_snapshot=snapshot,
        )
    coke_records.require_complete(request, result, snapshot)


def _save_error(result, snapshot):
    return coke_records.CokeRecordSaveError(preview_result=result, rule_snapshot=snapshot)


def _report_view(request, result, snapshot):
    if request.coke_payload is None:
        return None
    from uebench.application.coke_reporting import build_coke_report_view

    return build_coke_report_view(request, result, snapshot)


RECORD_OPERATIONS = StandardRecordOperations(
    calculate=calculate_record,
    validate=_validate_record,
    save_error=_save_error,
    report=_report_view,
)
