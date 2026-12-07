from uebench.domain.models import EvaluationResult, StandardDefinition


def assert_formal_numeric_trace(
    written: EvaluationResult, reopened: EvaluationResult, snapshot: StandardDefinition,
) -> None:
    """新正式记录的数值版本可追溯，读回后仍与当时的规则快照一致。"""
    assert written.numeric_contract_version == reopened.numeric_contract_version == "v1"
    assert written.numeric_profile_id == reopened.numeric_profile_id == "ECQUOTA_DECIMAL_FULL_VALUE_V1"
    assert written.calculator_version and written.calculator_version == reopened.calculator_version
    assert written.numeric_behavior_version and written.numeric_behavior_version == reopened.numeric_behavior_version
    assert written.rule_revision == reopened.rule_revision == snapshot.rule_revision
