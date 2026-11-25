"""宁夏产业标准候选试算。各指标独立使用正式引擎的全值比较方法。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal, DecimalException, localcontext
from importlib.resources import files
from pathlib import Path

from pydantic import BaseModel, Field

from uebench.domain.engine import EvaluationEngine
from uebench.domain.models import ComparisonDirection, GRADE_LABELS, StandardDefinition, parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

COAL = {"gb-29445-2025", "gb-29995-2024", "gb-30180-2024", "gb-29436-2023", "gb-21341-2022"}
METALS = {"gb-21346-2022", "gb-21347-2023", "gb-21351-2023", "gb-25324-2022", "gb-21370-2017"}
MATERIALS = {"gb-36888-2018", "gb-38263-2019", "gb-33654-2017", "gb-36892-2018", "gb-30526-2019"}
STANDARDS = frozenset(COAL | METALS | MATERIALS)


def load_rules(standard: StandardDefinition):
    if standard.id not in STANDARDS:
        raise ValueError("该标准尚未提供产业试算")
    name = standard.id + ".json"
    packaged = files("uebench").joinpath("resources", "industry_candidates", name)
    path = packaged if packaged.is_file() else Path(__file__).resolve().parents[3] / "data/definitions/candidates" / name
    payload = path.read_bytes()
    spec = json.loads(payload)
    if spec["standard_id"] != standard.id or spec["source_sha256"].lower() != standard.source_sha256.lower():
        raise ValueError("试算规则与已安装标准的原文版本不一致")
    canonical = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return spec, hashlib.sha256(canonical).hexdigest()


def adapter_for(standard_id):
    if standard_id in COAL:
        from uebench.domain.nx15 import coal as adapter
    elif standard_id in METALS:
        from uebench.domain.nx15 import metals as adapter
    elif standard_id in MATERIALS:
        from uebench.domain.nx15 import materials as adapter
    else:
        raise ValueError("未知产业标准")
    return adapter


def product_groups(spec):
    groups = {}
    for row in spec["rows"]:
        key = row.get("group") or row["key"]
        groups.setdefault(key, []).append(row)
    return groups


class MetricSnapshot(BaseModel):
    label: str
    metric: str
    unit: str
    actual: str
    limits: list[str | None] = Field(min_length=3, max_length=3)
    grade: str
    basis: str
    reference: str
    inputs: dict[str, str]


class IndustrySnapshot(BaseModel):
    format_version: str = Field(pattern=r"^uebench\.industry\.1$")
    standard_id: str
    standard_number: str
    title: str
    source_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    rule_revision: str
    calculator_version: str
    numeric_contract_version: str
    numeric_profile_id: str
    evaluated_at: str
    organization: str
    period: str
    results: list[MetricSnapshot] = Field(min_length=1)


def evaluate_metric(row, value, count=None):
    """直接值为按条款核算且完成修正的指标；火次作用于阈值。"""
    with localcontext(PROFILE.decimal_context()):
        actual = parse_decimal(value, field_name=row["metric"])
        minimum = Decimal(row.get("minimum_actual", "0"))
        if actual < minimum:
            raise ValueError(f"{row['metric']}低于可比值下界 {minimum}")
        limits = [parse_decimal(v, field_name="限额") if v is not None else None for v in row["limits"]]
        if "extra_per_count" in row:
            observed = parse_decimal(count, field_name=row["count_label"])
            base = Decimal(row["count_base"])
            if observed < base or (not row.get("count_fractional") and observed != observed.to_integral_value()):
                raise ValueError(f"{row['count_label']}无效，基准为{base}")
            limits = [limit + (observed - base) * Decimal(step) if limit is not None else None
                      for limit, step in zip(limits, row["extra_per_count"], strict=True)]
        grade = EvaluationEngine._grade(actual, {f"LEVEL_{i}": limit for i, limit in enumerate(limits, 1)
                                                 if limit is not None}, ComparisonDirection(row.get("comparison", "lte")))
        return str(actual), [None if v is None else str(v) for v in limits], grade


def assess(standard, group, entries, *, confirmed, organization="", period=""):
    if not confirmed:
        raise ValueError("请先核对所选产品的统计边界和修正条件")
    spec, revision = load_rules(standard)
    rows = product_groups(spec).get(group)
    if not rows or set(entries) != {r["key"] for r in rows}:
        raise ValueError("请完整填写所选产品的各项指标")
    adapter = adapter_for(standard.id)
    validate_group = getattr(adapter, "validate_group", None)
    if validate_group:
        validate_group(standard.id, entries)
    results = []
    with localcontext(PROFILE.decimal_context()):
        for row in rows:
            entry = entries[row["key"]]
            detail = entry.get("detail")
            inputs = {}
            try:
                if detail is None:
                    value = entry.get("value")
                else:
                    fields = adapter.fields(standard.id, row["key"])
                    if not fields or set(detail) != {key for key, _ in fields}:
                        raise ValueError("明细计量项不完整")
                    inputs.update({label: detail[key] for key, label in fields})
                    value = adapter.calculate(standard.id, row["key"], detail)
                if "extra_per_count" in row:
                    inputs[row["count_label"]] = entry.get("count", "")
                actual, limits, grade = evaluate_metric(row, value, entry.get("count"))
                grade_label = GRADE_LABELS[grade]
            except (ValueError, TypeError, DecimalException) as exc:
                reason = str(exc) if not isinstance(exc, DecimalException) else "数值超出计算范围"
                if len(rows) == 1:
                    raise ValueError(f"{row['metric']}：{reason}") from exc
                grade_label = "暂不能判定"
                actual = "—"
                limits = [None, None, None]
                inputs["待补或待核"] = reason
                if detail is None:
                    inputs["录入值"] = str(entry.get("value", ""))
            results.append(MetricSnapshot(label=row["label"], metric=row["metric"], unit=row["unit"],
                                          actual=actual, limits=limits, grade=grade_label,
                                          basis=row["basis"], reference=row["reference"], inputs=inputs))
    if all(item.grade == "暂不能判定" for item in results):
        raise ValueError("；".join(f"{i.metric}：{i.inputs['待补或待核']}" for i in results))
    return IndustrySnapshot(format_version="uebench.industry.1", standard_id=standard.id,
                            standard_number=standard.number, title=spec["title"], source_sha256=standard.source_sha256,
                            rule_revision=revision, calculator_version="industry-benchmark-v1",
                            numeric_contract_version=PROFILE.numeric_contract_version,
                            numeric_profile_id=PROFILE.numeric_profile_id,
                            evaluated_at=datetime.now(timezone.utc).isoformat(),
                            organization=organization, period=period, results=results)
