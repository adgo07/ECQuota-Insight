from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Protocol

from uebench.domain.engine import EvaluationEngine
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1
from uebench.domain.models import (
    EvaluationRequest,
    EvaluationResult,
    EvaluationSummary,
    StandardDefinition,
    StandardSelectionMode,
)

from .evaluation_support import evaluation_support_label, supports_formal_evaluation
from .product_scope import OUTSIDE_SCOPE_MESSAGE, is_in_product_scope
from .ports import EvaluationWriter
from .record_query import RecordListItem, RecordPage
from .standard_modules import get_record_operations
from .standard_record_operations import StandardRecordOperations


class StandardRepository(Protocol):
    def get_published(self, standard_id: str) -> StandardDefinition | None: ...

    def list_published(self) -> list[StandardDefinition]: ...

    def list_all(self) -> list[StandardDefinition]: ...

    def list_by_id(self, standard_id: str) -> list[StandardDefinition]: ...

    def list_installed_origins(self) -> dict[tuple[str, str, int], tuple[str, bool] | None]: ...

    def list_current(self, evaluation_date: date) -> list[StandardDefinition]: ...

    def list_historical(self) -> list[StandardDefinition]: ...

    def list_future(self, evaluation_date: date) -> list[StandardDefinition]: ...

    def get_for_evaluation(
        self,
        standard_id: str,
        evaluation_date: date,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> StandardDefinition | None: ...


class EvaluationRepository(Protocol):
    def query_page(self, *, query: str = "", status: str = "", page: int = 1, page_size: int = 20) -> RecordPage: ...
    def save(
        self,
        request: EvaluationRequest,
        result: EvaluationResult,
        standard_snapshot: StandardDefinition,
    ) -> None: ...

    def list_recent(self, limit: int = 100) -> list[EvaluationSummary]: ...

    def get(
        self, evaluation_id: str
    ) -> tuple[EvaluationRequest, EvaluationResult, StandardDefinition] | None: ...

    def count(self) -> int: ...

    def soft_delete(self, evaluation_id: str) -> bool: ...
    def deleted_summaries(self) -> list[RecordListItem]: ...
    def undelete(self, evaluation_id: str) -> bool: ...


class StandardCatalogService:
    """Application-layer standard selection shared by every UI adapter."""

    def __init__(self, standards: StandardRepository) -> None:
        self.standards = standards

    def list_all(self) -> list[StandardDefinition]:
        return [item for item in self.standards.list_all() if is_in_product_scope(item)]

    def list_by_id(self, standard_id: str) -> list[StandardDefinition]:
        if not is_in_product_scope(standard_id):
            return []
        return [item for item in self.standards.list_by_id(standard_id) if is_in_product_scope(item)]

    def get_published(self, standard_id: str) -> StandardDefinition | None:
        if not is_in_product_scope(standard_id):
            return None
        standard = self.standards.get_published(standard_id)
        return standard if standard is not None and is_in_product_scope(standard) else None

    def list_for_selection(
        self,
        evaluation_date: date,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> list[StandardDefinition]:
        if selection_mode is StandardSelectionMode.HISTORICAL:
            standards = self.standards.list_historical()
        elif selection_mode is StandardSelectionMode.FUTURE:
            standards = self.standards.list_future(evaluation_date)
        else:
            standards = self.standards.list_current(evaluation_date)
        return [item for item in standards if is_in_product_scope(item)]

    def resolve(
        self,
        standard_id: str,
        evaluation_date: date,
        selection_mode: StandardSelectionMode = StandardSelectionMode.CURRENT,
    ) -> StandardDefinition | None:
        if not is_in_product_scope(standard_id):
            return None
        standard = self.standards.get_for_evaluation(standard_id, evaluation_date, selection_mode)
        return standard if standard is not None and is_in_product_scope(standard) else None


class EvaluationService:
    def __init__(
        self,
        standards: StandardRepository,
        evaluations: EvaluationRepository,
        engine: EvaluationEngine | None = None,
        formal_evaluation_block: Callable[[], str | None] | None = None,
    ) -> None:
        self.standards = standards
        self.evaluations = evaluations
        self.engine = engine or EvaluationEngine(ECQUOTA_DECIMAL_FULL_VALUE_V1)
        self._formal_evaluation_block = formal_evaluation_block

    def _resolve_standard(self, request: EvaluationRequest) -> StandardDefinition:
        if not is_in_product_scope(request.standard_id):
            raise ValueError(OUTSIDE_SCOPE_MESSAGE)
        standard = self.standards.get_for_evaluation(
            request.standard_id,
            request.evaluation_date,
            request.selection_mode,
        )
        if standard is None:
            fallback = self.standards.get_published(request.standard_id)
            if fallback is None:
                raise LookupError(f"未找到已发布标准：{request.standard_id}")
            if not is_in_product_scope(fallback):
                raise ValueError(OUTSIDE_SCOPE_MESSAGE)
            raise ValueError(fallback.selection_warning(request.evaluation_date) or "所选标准不适用于当前评价日期。")
        if not is_in_product_scope(standard):
            raise ValueError(OUTSIDE_SCOPE_MESSAGE)
        return standard

    def _calculate(
        self, request: EvaluationRequest, standard: StandardDefinition, operations: StandardRecordOperations,
    ) -> EvaluationResult:
        if operations.calculate is not None:
            return operations.calculate(request, standard)
        if request.coke_payload is not None:
            raise ValueError("焦炭输入载荷与所选标准不一致")
        result = self.engine.evaluate(
            standard,
            request,
            allow_pre_effective=request.selection_mode is StandardSelectionMode.FUTURE,
        )
        selection_warning = standard.selection_warning(request.evaluation_date)
        if selection_warning and selection_warning not in result.warnings:
            result.warnings.append(selection_warning)
            for indicator_result in result.results:
                if selection_warning not in indicator_result.warnings:
                    indicator_result.warnings.append(selection_warning)
        return result

    def formal_evaluation_block_message(self) -> str | None:
        """Return the user-facing readiness message, if formal evaluation is paused."""
        if self._formal_evaluation_block is None:
            return None
        return self._formal_evaluation_block()

    def preview(self, request: EvaluationRequest) -> EvaluationResult:
        """Calculate a result without creating a formal evaluation record.

        已安装的产品范围内标准可以预览。只有正式评价能够写入记录，并受正式支持门禁约束。
        """
        standard = self._resolve_standard(request)
        operations = get_record_operations(standard.id)
        if operations.require_preview_rule is not None:
            operations.require_preview_rule(standard)
        return self._calculate(request, standard, operations)

    def evaluate(
        self,
        request: EvaluationRequest,
        save: EvaluationWriter | None = None,
    ) -> EvaluationResult:
        """Formal evaluation: the only path that writes an evaluation record.

        It is gated by the application-layer formal-scope registry
        (:mod:`uebench.application.evaluation_support`) *before* the standard is
        resolved, calculated or saved, so no adapter -- UI, Excel or a future one
        -- can produce a formal record for a standard outside the scope.  The
        check reads ``request.standard_id`` directly rather than the resolved
        definition, so changing ``selection_mode`` cannot slip an out-of-scope
        standard past it.
        """
        readiness_message = self.formal_evaluation_block_message()
        if readiness_message:
            raise ValueError(readiness_message)
        if not supports_formal_evaluation(request.standard_id):
            raise ValueError(
                f"{evaluation_support_label(request.standard_id)}：本版本不能用该标准形成正式评价记录。"
            )
        if request.selection_mode is StandardSelectionMode.FUTURE:
            raise ValueError("尚未实施标准只能预览，不能形成正式判定或保存评价记录。")
        standard = self._resolve_standard(request)
        operations = get_record_operations(standard.id)
        if operations.prepare is not None:
            request = operations.prepare(request, standard)
        result = self._calculate(request, standard, operations)
        if operations.validate is not None:
            operations.validate(request, result, standard)
        try:
            writer = self.evaluations.save if save is None else save
            writer(request, result, standard)
        except Exception as exc:
            if operations.save_error is not None:
                raise operations.save_error(result, standard) from exc
            raise
        return result
