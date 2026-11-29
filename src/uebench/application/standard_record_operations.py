"""标准模块对正式记录生命周期的扩展。是否允许正式保存由应用门禁决定。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from uebench.domain.models import EvaluationRequest, EvaluationResult, StandardDefinition

if TYPE_CHECKING:
    from .reporting import CementReportView, ReportView


@dataclass(frozen=True, kw_only=True)
class StandardRecordOperations:
    require_preview_rule: Callable[[StandardDefinition], None] | None = None
    prepare: Callable[[EvaluationRequest, StandardDefinition], EvaluationRequest] | None = None
    calculate: Callable[[EvaluationRequest, StandardDefinition], EvaluationResult] | None = None
    validate: Callable[[EvaluationRequest, EvaluationResult, StandardDefinition], None] | None = None
    save_error: Callable[[EvaluationResult, StandardDefinition], Exception] | None = None
    report: Callable[[EvaluationRequest, EvaluationResult, StandardDefinition], ReportView | CementReportView | None] | None = None


DEFAULT_RECORD_OPERATIONS = StandardRecordOperations()
