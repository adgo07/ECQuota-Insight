"""GB 30185—2025 铝（塑）复合板候选试算。"""

from uebench.application.industry_benchmark import IndustrySnapshot, _assess, _load_candidate_rules
from uebench.domain.models import StandardDefinition
from uebench.domain import gb30185 as TRIAL_ADAPTER


STANDARD_ID = TRIAL_ADAPTER.STANDARD_ID
MODE = "trial"


def load_trial_rules(standard: StandardDefinition):
    if standard.id != STANDARD_ID:
        raise ValueError("所选标准与铝（塑）复合板试算模块不一致")
    return _load_candidate_rules(standard)


def assess_industry(
    standard: StandardDefinition, group, entries, *, confirmed, organization="", period=""
) -> IndustrySnapshot:
    if standard.id != STANDARD_ID:
        raise ValueError("所选标准与铝（塑）复合板试算模块不一致")
    return _assess(
        standard, group, entries, confirmed=confirmed, organization=organization, period=period,
        adapter=TRIAL_ADAPTER,
    )
