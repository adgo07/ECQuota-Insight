"""水泥正式保存策略；与界面及存储实现无关。"""
from __future__ import annotations
import hashlib
import json
from decimal import Decimal

from uebench.domain.gb16780 import (
    ADOPTION_MARKER, ACTUALS, CALCULATOR_VERSION, NUMERIC_BEHAVIOR_VERSION, PRODUCT_ID,
    RATIO_MODES, NodeError, adopted, clinker_ratio, input_number,
)
from uebench.domain.models import Grade, InputMode, StandardDefinition
from .gb29446 import GB29446_PERIOD_OPTIONS, decode_period_notes

MODE_LABELS = {
    "integrated": "自产熟料并生产水泥", "partial_purchase": "部分外购熟料生产水泥",
    "clinker_only": "仅生产熟料", "purchased_clinker_grinding": "全部外购熟料粉磨站",
}
APPLICABLE = {
    "integrated": frozenset(ACTUALS), "partial_purchase": frozenset(ACTUALS),
    "clinker_only": frozenset({"clinker.comprehensive", "clinker.electricity", "clinker.coal"}),
    "purchased_clinker_grinding": frozenset({"cement-preparation.electricity"}),
}
COMPLETE_GRADES = {Grade.LEVEL_1, Grade.LEVEL_2, Grade.LEVEL_3, Grade.NOT_QUALIFIED}
APPROVED_RULE_SHA256 = "5c1c6a879cabc2ad7da64924dc564f084ff86ead8128ad08db31c2e25b98598c"
RULE_UNAVAILABLE = "配套水泥规则须为已采用冻结映射 V1.2 的签名版本，请安装完整的配套软件。"


def _snapshot_sha256(snapshot: StandardDefinition) -> str:
    return hashlib.sha256(json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False,
                                     sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def approved_rule_adopted(snapshot: StandardDefinition) -> bool:
    """核对已配套 r3 的完整规范规则身份，旧快照的历史读取另走原路径。"""
    return adopted(snapshot) and _snapshot_sha256(snapshot) == APPROVED_RULE_SHA256


def require_approved_rule(snapshot: StandardDefinition) -> None:
    if not approved_rule_adopted(snapshot):
        raise ValueError(RULE_UNAVAILABLE)


def require_formal_request(request, snapshot):
    if request.input_mode is not InputMode.DETAIL:
        raise ValueError("水泥正式评价仅支持原始明细计算，不接受直接输入最终单位值。")
    require_approved_rule(snapshot)
    if request.product_id != PRODUCT_ID:
        raise ValueError("请选择配套水泥规则的评价产品。")


class IncompleteCementEvaluationError(ValueError):
    """正式评价未保存；携带同一次执行的部分预览，不能误报成功。"""

    def __init__(self, preview_result, problems):
        self.preview_result = preview_result
        self.problems = tuple(problems)
        super().__init__("部分预览，尚未生成记录：" + "；".join(self.problems))


def completeness_problems(request, result, snapshot, *, require_period=True, historical_read=False):
    problems = []
    if ((not adopted(snapshot) and not (historical_read and snapshot.rule_revision == 2
                 and snapshot.id == "gb-16780-2021"
                 and snapshot.products and snapshot.products[0].id == PRODUCT_ID
                 and ADOPTION_MARKER in snapshot.corrections)) or request.input_mode is not InputMode.DETAIL
            or request.product_id != PRODUCT_ID or result.product_id != PRODUCT_ID
            or result.standard_id != request.standard_id or result.rule_revision != snapshot.rule_revision
            or result.standard_version != snapshot.version or request.standard_id != snapshot.id
            or result.numeric_contract_version != "v1"
            or result.calculator_version != CALCULATOR_VERSION
            or result.numeric_behavior_version not in ({NUMERIC_BEHAVIOR_VERSION, "gb16780-v1.2-full-value-v1"} if historical_read else {NUMERIC_BEHAVIOR_VERSION})
            or result.numeric_profile_id != "ECQUOTA_DECIMAL_FULL_VALUE_V1"):
        problems.append("请求、结果与水泥规则身份不一致")
    if result.rule_snapshot_sha256 != _snapshot_sha256(snapshot):
        problems.append("结果与保存规则快照校验不一致")
    if require_period:
        first = (request.notes or "").splitlines()
        code, custom, _ = decode_period_notes(request.notes)
        original = first[0].split("：", 1)[-1] if first else ""
        if (not first or not first[0].startswith("核算周期：") or original not in GB29446_PERIOD_OPTIONS
                or (code == "自定义" and not custom.strip())):
            problems.append("请填写统计期")
    expected_pairs = {(line.line_id, key) for line in request.cement_lines for key in ACTUALS}
    actual_pairs = [(item.line_id, item.indicator_id) for item in result.results]
    if not expected_pairs or set(actual_pairs) != expected_pairs or len(actual_pairs) != len(expected_pairs):
        problems.append("分线结果含缺项、重复或不匹配的指标")
    by_pair = {(item.line_id, item.indicator_id): item for item in result.results}
    for line in request.cement_lines:
        if not historical_read:
            # 旧快照缺省 manual 只用于保真读取；新记录必须保留真实计算来源。
            if line.clinker_ratio_mode != "automatic":
                problems.append(f"{line.line_name}：新记录的熟料配比来源必须为自动计算")
            if line.production_mode in RATIO_MODES:
                try:
                    expected_ratio = clinker_ratio(line.inputs)
                    saved_ratio = input_number(line.inputs.get("cement.clinker_percent"), "cement.clinker_percent")
                    item = by_pair.get((line.line_id, "cement.comprehensive_energy"))
                    ratio_steps = ([step for step in item.calculation_trace if step.expression == "P_shx/P_s×100"]
                                   if item else [])
                    if (saved_ratio != expected_ratio or len(ratio_steps) != 1
                            or any(not isinstance(step.value, Decimal) or not step.value.is_finite()
                                   or step.value != expected_ratio or step.unit != "%" for step in ratio_steps)):
                        problems.append(f"{line.line_name}：保存配比、原始数量与计算来源不一致")
                except NodeError as exc:
                    problems.append(f"{line.line_name}：{exc}")
        for key in ACTUALS:
            item = by_pair.get((line.line_id, key))
            if item is None:
                continue
            if key not in APPLICABLE[line.production_mode]:
                if item.grade is not Grade.NOT_APPLICABLE or item.actual_value is not None:
                    problems.append(f"{line.line_name}：不适用指标结果不一致")
                continue
            if (item.grade not in COMPLETE_GRADES or item.actual_value is None or not item.actual_value.is_finite()
                    or set(item.corrected_thresholds) != {"LEVEL_1", "LEVEL_2", "LEVEL_3"}
                    or any(not value.is_finite() for value in item.corrected_thresholds.values())):
                problems.append(f"{line.line_name}：{item.indicator_name}无法完整判级")
            elif not (item.corrected_thresholds["LEVEL_1"] <= item.corrected_thresholds["LEVEL_2"] <= item.corrected_thresholds["LEVEL_3"]):
                problems.append(f"{line.line_name}：{item.indicator_name}有效限额顺序无效")
    return list(dict.fromkeys(problems))


def require_complete(request, result, snapshot):
    problems = completeness_problems(request, result, snapshot)
    if problems:
        raise IncompleteCementEvaluationError(result, problems)


def calculated_ratio_request(request):
    """为新保存请求记录计算配比；不改调用方对象或任何历史快照。"""
    from uebench.domain.gb16780 import RATIO_MODES, NodeError, clinker_ratio
    from uebench.domain.models import InputValue
    normalized = request.model_copy(deep=True)
    for line in normalized.cement_lines:
        line.clinker_ratio_mode = "automatic"
        line.inputs.pop("cement.clinker_percent", None)
        if line.production_mode in RATIO_MODES:
            try:
                line.inputs["cement.clinker_percent"] = InputValue(value=str(clinker_ratio(line.inputs)), unit="%")
            except NodeError:
                pass  # Engine 提供部分预览；完整性门禁禁止保存。
    return normalized
