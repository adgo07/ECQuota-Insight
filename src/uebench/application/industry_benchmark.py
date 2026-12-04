"""宁夏产业标准候选试算。各指标独立使用正式引擎的全值比较方法。"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException, localcontext
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from uebench.application import remaining_standards
from uebench.application.product_scope import (
    OUTSIDE_SCOPE_MESSAGE, is_in_product_scope, is_trial_identity_in_product_scope,
)
from uebench.application.trial_provenance import TrialBuildIdentity, current_trial_build
from uebench.domain.engine import EvaluationEngine
from uebench.domain.models import ComparisonDirection, Grade, GRADE_LABELS, StandardDefinition, parse_decimal
from uebench.domain.nx15 import construction_products
from uebench.domain.nx15.reporting_period import date_range
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

INDUSTRY_CALCULATOR_VERSION = "industry-benchmark-v5"
INDUSTRY_NUMERIC_BEHAVIOR_VERSION = "industry-benchmark-full-value-v2"
INDUSTRY_SNAPSHOT_FORMAT = "uebench.industry.4"
TRIAL_USE_NOTE = "指标试算用于核对数据和了解限额，不生成正式评价记录。"

COAL = {"gb-29445-2025", "gb-29995-2024", "gb-30180-2024", "gb-29436-2023", "gb-21341-2022"}
METALS = {"gb-21346-2022", "gb-21347-2023", "gb-21351-2023", "gb-25324-2022", "gb-21370-2017"}
MATERIALS = {"gb-36888-2018", "gb-38263-2019", "gb-33654-2017", "gb-36892-2018", "gb-30526-2019"}
POWER_METALS = {"gb-21256-2025", "gb-21258-2024", "gb-45247-2025", "gb-31335-2024", "gb-21350-2023"}
PROCESS_CHEMISTRY = {"gb-21257-2024", "gb-21343-2023", "gb-29140-2024", "gb-29449-2024", "gb-29438-2012"}
CONSTRUCTION = {"gb-21252-2023", "gb-21340-2019", "gb-30183-2013", "gb-30184-2013", "gb-36891-2018"}
BATCH_ONE = frozenset(COAL | METALS | MATERIALS)
BATCH_TWO = frozenset(POWER_METALS | PROCESS_CHEMISTRY | CONSTRUCTION)
STANDARDS = BATCH_ONE | BATCH_TWO | remaining_standards.STANDARDS


def load_rules(standard: StandardDefinition):
    from .standard_modules import get_standard_module

    if not is_in_product_scope(standard):
        raise ValueError(OUTSIDE_SCOPE_MESSAGE)

    operation = getattr(get_standard_module(standard.id), "load_trial_rules", None)
    if operation is not None:
        return operation(standard)
    if standard.id not in STANDARDS:
        raise ValueError("该标准尚未提供产业试算")
    return _load_candidate_rules(standard)


def _load_candidate_rules(standard: StandardDefinition):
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
    from .standard_modules import get_standard_module

    registered_adapter = getattr(get_standard_module(standard_id), "TRIAL_ADAPTER", None)
    if registered_adapter is not None:
        return registered_adapter
    if standard_id in COAL:
        from uebench.domain.nx15 import coal as adapter
    elif standard_id in METALS:
        from uebench.domain.nx15 import metals as adapter
    elif standard_id in MATERIALS:
        from uebench.domain.nx15 import materials as adapter
    elif standard_id in POWER_METALS:
        from uebench.domain.nx15 import power_metals as adapter
    elif standard_id in PROCESS_CHEMISTRY:
        from uebench.domain.nx15 import process_chemistry as adapter
    elif standard_id in CONSTRUCTION:
        from uebench.domain.nx15 import construction_products as adapter
    else:
        return remaining_standards.adapter_for(standard_id)
    return adapter


def product_groups(spec):
    groups = {}
    for row in spec["rows"]:
        key = row.get("group") or row["key"]
        groups.setdefault(key, []).append(row)
    return groups


class MetricSnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")

    label: str
    metric: str
    unit: str
    actual: str
    limits: list[str | None] = Field(min_length=3, max_length=3)
    criterion: str | None = None
    numeric_subprofile: str | None = None
    row_key: str | None = None
    input_mode: Literal["direct", "detail"] | None = None
    comparison: Literal["lte", "gte"] | None = None
    grade: str
    basis: str
    reference: str
    inputs: dict[str, str]
    basic_inputs: dict[str, JsonValue] = Field(default_factory=dict)
    share_quantities: dict[str, dict[str, str]] = Field(default_factory=dict)

    @property
    def actual_text(self):
        if "e" in self.actual.lower():
            try:
                value = Decimal(self.actual)
            except DecimalException:
                return self.actual
            if value.is_finite() and -6 <= value.adjusted() <= 12:
                return format(value, "f")
        return self.actual

    def limits_text(self):
        operator = {"lte": "≤", "gte": "≥"}.get(self.comparison, "")
        return "　".join(f"{self.criterion or str(i) + '级'} {operator}{value}"
                         for i, value in enumerate(self.limits, 1) if value is not None)


class IndustrySnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")

    format_version: str = Field(pattern=r"^uebench\.industry\.[1-4]$")
    standard_id: str
    standard_number: str
    title: str
    source_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    rule_revision: str
    calculator_version: str
    numeric_contract_version: str
    numeric_profile_id: str
    numeric_behavior_version: str | None = Field(default=None, min_length=1)
    build_identity: TrialBuildIdentity | None = None
    legacy_format_version: Literal["uebench.industry.3"] | None = None
    evaluated_at: str
    calculation_id: UUID | None = None
    organization: str
    period: str
    calculation_record: dict | None = None
    edition_note: str = ""
    group_key: str | None = None
    period_note: str = ""
    rule_source: Literal["bundled_trial", "approved_cement"] | None = None
    results: list[MetricSnapshot] = Field(min_length=1)

    @property
    def rule_source_note(self) -> str:
        if self.rule_source == "bundled_trial":
            return "使用随软件提供的独立试算规则。试算规则未纳入签署标准包。"
        if self.rule_source == "approved_cement":
            return "水泥分线试算采用已确认的核算规则。"
        return "该试算记录未注明规则来源类别。"

    @model_validator(mode="after")
    def require_provenance(self) -> IndustrySnapshot:
        from .standard_modules import GB16780_STANDARD_ID

        if self.rule_source is not None:
            expected = "approved_cement" if self.standard_id == GB16780_STANDARD_ID else "bundled_trial"
            if self.rule_source != expected:
                raise ValueError("试算规则来源与保存的标准版本不一致")
        if self.legacy_format_version is not None:
            if self.format_version != INDUSTRY_SNAPSHOT_FORMAT or not self._has_raw_quantities():
                raise ValueError("历史格式标识仅用于保留第 3 版记录中的原始基础量")
            return self
        if self.format_version == INDUSTRY_SNAPSHOT_FORMAT and (
            self.build_identity is None or not self.numeric_behavior_version
        ):
            raise ValueError("此版本的试算记录缺少构建身份或数值行为版本")
        return self

    def _has_raw_quantities(self) -> bool:
        return any(item.basic_inputs or item.share_quantities for item in self.results)

    def saved_json(self) -> str:
        """保护曾在第 3 版中提前写入的基础量，防止旧软件读取后另存时丢弃。"""
        self.require_product_scope()
        if self.format_version == "uebench.industry.3" and self._has_raw_quantities():
            saved = self.model_copy(update={
                "format_version": INDUSTRY_SNAPSHOT_FORMAT,
                "legacy_format_version": self.format_version,
            })
        else:
            saved = self
        return saved.model_dump_json(indent=2, exclude_unset=True)

    def require_product_scope(self) -> None:
        """按保存的标准身份校验范围，旧试算简称仍按原文显示。"""
        from .standard_modules import GB16780_STANDARD_ID

        registered = self.standard_id in STANDARDS or self.standard_id == GB16780_STANDARD_ID
        if not registered or not is_trial_identity_in_product_scope(
            self.standard_id, self.standard_number, self.title,
            legacy_title=self.format_version in {"uebench.industry.1", "uebench.industry.2"},
        ):
            raise ValueError(OUTSIDE_SCOPE_MESSAGE)


def context_fields(adapter, standard_id, row_key):
    provider = getattr(adapter, "context_fields", None)
    return provider(standard_id, row_key) if provider else []


def evaluate_metric(row, value, count=None, *, standard_id=None, conditions=None, adapter=None,
                    share_quantities=None):
    """直接值为按条款核算且完成修正的指标；火次作用于阈值。"""
    with localcontext(PROFILE.decimal_context()):
        actual = parse_decimal(value, field_name=row["metric"])
        minimum = Decimal(row.get("minimum_actual", "0"))
        if not row.get("allow_negative") and actual < minimum:
            raise ValueError(f"{row['metric']}低于可比值下界 {minimum}")
        limits = [parse_decimal(v, field_name="限额") if v is not None else None for v in row["limits"]]
        if "extra_per_count" in row:
            observed = parse_decimal(count, field_name=row["count_label"])
            base = Decimal(row["count_base"])
            if observed < base or (not row.get("count_fractional") and observed != observed.to_integral_value()):
                raise ValueError(f"{row['count_label']}无效，基准为{base}")
            limits = [limit + (observed - base) * Decimal(step) if limit is not None else None
                      for limit, step in zip(limits, row["extra_per_count"], strict=True)]
        if standard_id:
            if adapter is None:
                adapter = adapter_for(standard_id)
            prepare = getattr(adapter, "prepare_actual", None)
            if prepare:
                actual = prepare(standard_id, row["key"], actual)
            if context_fields(adapter, standard_id, row["key"]):
                if share_quantities is not None:
                    conditions, _ = construction_products.share_conditions(
                        standard_id, row["key"], conditions or {}, share_quantities
                    )
                limits = adapter.evaluated_limits(standard_id, row["key"], limits, conditions or {})
        grade = EvaluationEngine._grade(actual, {f"LEVEL_{i}": limit for i, limit in enumerate(limits, 1)
                                                 if limit is not None}, ComparisonDirection(row.get("comparison", "lte")))
        return str(actual), [None if v is None else str(v) for v in limits], grade


def assess(standard, group, entries, *, confirmed=None, organization="", period=""):
    from .standard_modules import get_standard_module

    operation = getattr(get_standard_module(standard.id), "assess_industry", _assess)
    return operation(standard, group, entries, confirmed=confirmed, organization=organization, period=period)


def _assess(standard, group, entries, *, confirmed, organization="", period="", adapter=None):
    # 旧调用如显式声明尚未核对，沿用原阻断。桌面按实际选择及工况字段校验。
    if confirmed is not None and not confirmed:
        raise ValueError("请先核对所选产品的统计边界和修正条件")
    spec, revision = load_rules(standard)
    rows = product_groups(spec).get(group)
    if not rows or set(entries) != {r["key"] for r in rows}:
        raise ValueError("请完整填写所选产品的各项指标")
    if adapter is None:
        adapter = adapter_for(standard.id)
    from uebench.domain.trial_basic_inputs import derive_entry

    entries = dict(entries)
    traces = {}
    errors = {}
    for row in rows:
        key = row["key"]
        if entries[key].get("basic_inputs"):
            try:
                fields = {"detail": dict(adapter.fields(standard.id, key)),
                          "context": dict(context_fields(adapter, standard.id, key))}
                entries[key], traces[key] = derive_entry(standard.id, key, entries[key], fields)
            except (ValueError, TypeError, DecimalException) as exc:
                errors[key] = str(exc)
    validate_group = getattr(adapter, "validate_group", None)
    if validate_group:
        validate_group(standard.id, {key: entry for key, entry in entries.items() if key not in errors})
    results = []
    with localcontext(PROFILE.decimal_context()):
        for row in rows:
            entry = entries[row["key"]]
            detail = entry.get("detail")
            inputs = dict(traces.get(row["key"], {}))
            share_trace = {}
            try:
                if row["key"] in errors:
                    raise ValueError(errors[row["key"]])
                if detail is not None and entry.get("value") is not None:
                    raise ValueError("同一指标请只提供直接值或明细")
                conditions = entry.get("conditions", {})
                expected_fields = dict(context_fields(adapter, standard.id, row["key"]))
                if conditions.keys() - expected_fields.keys():
                    raise ValueError("存在不适用于本工艺的修正条件")
                inputs.update({label: conditions[key] for key, label in expected_fields.items()
                               if key in conditions and conditions[key] != ""})
                share_quantities = entry.get("share_quantities")
                conditions, share_trace = construction_products.share_conditions(
                    standard.id, row["key"], conditions, share_quantities, detail=detail
                )
                inputs.update(share_trace)
                if detail is None:
                    value = entry.get("value")
                    if value is None or isinstance(value, str) and not value.strip():
                        raise ValueError(f"请填写{row['metric']}（{row['unit']}），或按明细计算")
                else:
                    if share_quantities is not None and detail.get("output") in (None, ""):
                        detail = {**detail, "output": construction_products.output_from_shares(conditions)}
                    fields = dict(adapter.fields(standard.id, row["key"]))
                    normalize_detail = getattr(adapter, "normalize_detail", None)
                    if normalize_detail and detail.keys() != fields.keys():
                        detail = normalize_detail(standard.id, row["key"], detail)
                    if not fields or detail.keys() != fields.keys():
                        raise ValueError("明细计量项不完整")
                    inputs.update({label: detail[key] for key, label in fields.items()})
                    value = adapter.calculate(standard.id, row["key"], detail)
                    if detail_trace := getattr(adapter, "detail_trace", None):
                        inputs.update(detail_trace(standard.id, row["key"], detail))
                if "extra_per_count" in row:
                    inputs[row["count_label"]] = entry.get("count", "")
                if row.get("rounding_source"):
                    inputs["修约前数值"] = str(value)
                    inputs["修约依据"] = str(row["rounding_source"])
                actual, limits, grade = evaluate_metric(
                    row, value, entry.get("count"), standard_id=standard.id, conditions=conditions, adapter=adapter
                )
                grade_label = GRADE_LABELS[grade]
                if row.get("criterion"):
                    grade_label = ("未达到" if grade == Grade.NOT_QUALIFIED else "符合") + row["criterion"]
                elif grade == Grade.NOT_QUALIFIED and not limits[2]:
                    grade_label = "未达到适用等级"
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
            # 原始类型先经 Numeric 校验；仅将留存给人阅读的输入转成文字。
            input_text = {label: "" if value is None else str(value) for label, value in inputs.items()}
            results.append(MetricSnapshot(label=row["label"], metric=row["metric"], unit=row["unit"],
                                          actual=actual, limits=limits, grade=grade_label,
                                          row_key=row["key"], input_mode="detail" if detail is not None else "direct",
                                          comparison=row.get("comparison", "lte"),
                                          criterion=row.get("criterion"), numeric_subprofile=row.get("numeric_subprofile"),
                                          basis=row["basis"], reference=row["reference"], inputs=input_text,
                                          basic_inputs=entry.get("basic_inputs", {}),
                                          share_quantities={group: {k: str(v) for k, v in values.items()}
                                                            for group, values in entry["share_quantities"].items()}
                                          if share_trace else {}))
    if all(item.grade == "暂不能判定" for item in results):
        raise ValueError("；".join(f"{i.metric}：{i.inputs['待补或待核']}" for i in results))
    period_checker = getattr(adapter, "period_note", None)
    period_note = period_checker(standard.id, period) if period_checker else ""
    dates = date_range(period)
    if dates and dates[0] < standard.effective_date:
        timing = "早于" if dates[1] < standard.effective_date else "跨越"
        edition_note = f"统计期{timing}本版实施日（{standard.effective_date}），实施日前的数据仅作试算。"
        period_note = " ".join(filter(None, (edition_note, period_note)))
    if dates and standard.obsolete_date and dates[1] >= standard.obsolete_date:
        timing = "跨越" if dates[0] < standard.obsolete_date else "已到达或晚于"
        notice = f"统计期{timing}本版替代或废止日（{standard.obsolete_date}）。"
        notice = " ".join(filter(None, (notice, edition_replacement_notice(standard))))
        period_note = " ".join(filter(None, (notice, period_note)))
    return IndustrySnapshot(format_version=INDUSTRY_SNAPSHOT_FORMAT, standard_id=standard.id,
                            group_key=group, period_note=period_note,
                            standard_number=standard.number, title=spec["title"], source_sha256=standard.source_sha256,
                            rule_revision=revision, calculator_version=INDUSTRY_CALCULATOR_VERSION,
                            numeric_contract_version=PROFILE.numeric_contract_version,
                            numeric_profile_id=PROFILE.numeric_profile_id,
                            numeric_behavior_version=INDUSTRY_NUMERIC_BEHAVIOR_VERSION,
                            build_identity=current_trial_build(),
                            calculation_id=uuid4(),
                            evaluated_at=datetime.now(timezone.utc).isoformat(),
                            organization=organization, period=period,
                            edition_note=edition_notice(standard), rule_source="bundled_trial",
                            results=results)


def _standard_number(value: str) -> str:
    return "GB " + value[3:] if value.startswith("gb-") else value


@cache
def _catalogue_predecessors() -> dict[str, tuple[str, ...]]:
    previous = {}
    directory = files("uebench").joinpath("resources", "edition_catalogue")
    if not directory.is_dir():
        return previous
    for item in directory.iterdir():
        if not item.name.endswith(".json"):
            continue
        try:
            payload = json.loads(item.read_text(encoding="utf-8"))
            number = payload["number"]
        except (OSError, ValueError, KeyError):
            continue
        for successor in payload.get("replaced_by", ()):
            key = _standard_number(successor)
            previous[key] = (*previous.get(key, ()), number)
    return previous


def edition_replacement_notice(standard: StandardDefinition, on_date: date | None = None) -> str:
    today = on_date or date.today()
    replacements = "、".join(_standard_number(value) for value in standard.replaced_by)
    if replacements and standard.obsolete_date:
        if today < standard.obsolete_date:
            last_day = standard.obsolete_date - timedelta(days=1)
            return f"本版适用至 {last_day}，自 {standard.obsolete_date} 起由 {replacements} 替代。"
        return f"本版自 {standard.obsolete_date} 起由 {replacements} 替代。"
    if replacements:
        return f"接替版本为 {replacements}。"
    predecessors = dict.fromkeys((
        *map(_standard_number, standard.supersedes),
        *_catalogue_predecessors().get(standard.number, ()),
    ))
    if predecessors:
        return f"本版自 {standard.effective_date} 起替代 {'、'.join(predecessors)}。"
    return ""


def edition_notice(standard):
    if relationship := edition_replacement_notice(standard):
        if date.today() < standard.effective_date:
            return f"实施前试算。{relationship}"
        return relationship
    if date.today() < standard.effective_date:
        return f"实施前试算。本版自{standard.effective_date.isoformat()}实施。"
    if standard.obsolete_date:
        return f"本版适用至{standard.obsolete_date.isoformat()}之前，请按统计期核对版本。"
    return ""
