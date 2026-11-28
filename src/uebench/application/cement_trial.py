"""水泥候选入口复用冻结 V1.2 分线计算，结果保存为独立试算快照。"""
from importlib.resources import files
from pathlib import Path

from uebench.application.gb29446 import decode_period_notes
from uebench.application.industry_benchmark import IndustrySnapshot, MetricSnapshot, edition_notice
from uebench.domain.engine import EvaluationEngine
from uebench.domain.gb16780 import adopted
from uebench.domain.models import Grade, GRADE_LABELS, StandardDefinition


def trial_definition(catalogue):
    name = "gb-16780-2021-r3-candidate.json"
    path = files("uebench").joinpath("resources", "cement_trial", name)
    if not path.is_file():
        path = Path(__file__).resolve().parents[3] / "standards/development/GB16780-2021" / name
    definition = StandardDefinition.model_validate_json(path.read_bytes())
    if catalogue.id != definition.id or catalogue.source_sha256 != definition.source_sha256 or not adopted(definition):
        raise ValueError("水泥候选规则与所选标准原文或冻结映射不一致")
    return definition


def assess_cement(catalogue, request):
    definition = trial_definition(catalogue)
    result = EvaluationEngine().evaluate(definition, request)
    comparisons = {
        indicator.id: indicator.comparison.value
        for product in definition.products if product.id == result.product_id
        for indicator in product.indicators
    }
    metrics = []
    for item in result.results:
        if item.grade == Grade.NOT_APPLICABLE:
            continue
        limits = [item.corrected_thresholds.get(f"LEVEL_{i}") for i in range(1, 4)]
        metrics.append(MetricSnapshot(
            label=item.line_name or "生产线", metric=item.indicator_name, unit=item.unit,
            actual=str(item.actual_value) if item.actual_value is not None else "—",
            limits=[str(v) if v is not None else None for v in limits],
            grade="暂不能判定" if item.grade == Grade.INCOMPLETE else GRADE_LABELS[item.grade],
            reference="、".join(dict.fromkeys(s.table or s.clause or f"第{s.page}页" for s in item.source_references)),
            basis="按冻结映射 V1.2 分线核算，采用本线适用的修正限额。",
            row_key=f"{item.line_id}:{item.indicator_id}", input_mode="detail",
            comparison=comparisons[item.indicator_id],
            inputs={"待补或待核": "；".join(item.warnings)} if item.warnings else {},
        ))
    if not metrics:
        raise ValueError("未找到适用于所选生产方式的指标")
    period, custom, _ = decode_period_notes(request.notes)
    return IndustrySnapshot(format_version="uebench.industry.3", standard_id=definition.id,
        standard_number=definition.number, title=definition.title, source_sha256=definition.source_sha256,
        rule_revision=result.rule_snapshot_sha256, calculator_version=result.calculator_version,
        numeric_contract_version=result.numeric_contract_version, numeric_profile_id=result.numeric_profile_id,
        evaluated_at=result.evaluated_at.isoformat(), organization=request.organization_name or "",
        period=custom if period == "自定义" else period, group_key="cement-lines",
        edition_note=edition_notice(catalogue),
        calculation_record={"request": request.model_dump(mode="json"), "result": result.model_dump(mode="json")},
        results=metrics)

