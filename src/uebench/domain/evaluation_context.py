"""计算输入上下文与共有校验异常。"""

from .models import CalculationStep, Scalar


class EvaluationValidationError(ValueError):
    """The request cannot be formally evaluated."""


class MissingInputError(EvaluationValidationError):
    pass


class RuleEvaluationError(EvaluationValidationError):
    pass


class EvaluationContext:
    def __init__(
        self,
        values: dict[str, Scalar],
        units: dict[str, str | None],
        pre_steps: list[CalculationStep] | None = None,
        input_labels: dict[str, str] | None = None,
    ) -> None:
        self.values = values
        self.units = units
        self.pre_steps = pre_steps or []
        self.input_labels = input_labels or {}

    def require(self, key: str) -> Scalar:
        if key not in self.values or self.values[key] is None or self.values[key] == "":
            raise MissingInputError(f"缺少输入：{self.input_labels.get(key, key)}")
        return self.values[key]
