"""按标准注册领域计算入口，通用引擎负责统一的计算前置条件。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .engine import EvaluationValidationError
from .models import CEMENT_STANDARD_ID, EvaluationRequest, EvaluationResult, StandardDefinition

if TYPE_CHECKING:
    from .engine import EvaluationEngine


_CEMENT_DETAILS = (CEMENT_STANDARD_ID, "水泥专用明细不能用于其他标准")
_PAYLOAD_OWNERS = {
    "cement_lines": _CEMENT_DETAILS,
    "cement_shared_energy": _CEMENT_DETAILS,
}


def _evaluate_gb16780(
    engine: EvaluationEngine, standard: StandardDefinition, request: EvaluationRequest,
) -> EvaluationResult | None:
    from .gb16780 import evaluate_cement_revision

    return evaluate_cement_revision(engine, standard, request)


_STANDARD_CALCULATIONS = {
    CEMENT_STANDARD_ID: _evaluate_gb16780,
}


def evaluate_specialized(
    engine: EvaluationEngine, standard: StandardDefinition, request: EvaluationRequest,
) -> EvaluationResult | None:
    # 读取当前字段值，兼容旧调用向默认明细列表原位追加数据。
    for field, value in vars(request).items():
        ownership = _PAYLOAD_OWNERS.get(field)
        if ownership is not None and value:
            owner, message = ownership
            if owner != standard.id:
                raise EvaluationValidationError(message)
    calculation = _STANDARD_CALCULATIONS.get(standard.id)
    return calculation(engine, standard, request) if calculation else None
