"""试点的按需加载、实际应用入口与既有保存门禁。"""

from dataclasses import replace
from datetime import date
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.test_coke_records import sample
from uebench.application.cement_trial import assess_cement
from uebench.application.industry_benchmark import IndustrySnapshot, adapter_for, assess, load_rules
from uebench.application.reporting import build_report_view
from uebench.application.services import EvaluationService
from uebench.application.standard_modules import get_standard_module
from uebench.domain.models import CementLineInput, EvaluationRequest, Grade, InputMode, InputValue, StandardDefinition


ROOT = Path(__file__).resolve().parents[1]


def definition(standard_id):
    path = ROOT / "data" / "definitions" / f"{standard_id}.json"
    return StandardDefinition.model_validate_json(path.read_bytes())


@pytest.mark.parametrize(("standard_id", "module_name", "mode"), [
    ("gb-30185-2025", "gb30185", "trial"),
    ("gb-16780-2021", "gb16780", "formal"),
    ("gb-21342-2025", "gb21342", "formal"),
])
def test_only_requested_builtin_module_loads_without_desktop_or_storage(standard_id, module_name, mode):
    script = """
import sys

sys.path.insert(0, "src")
from uebench.application.standard_modules import get_standard_module

standard_id, module_name, mode = sys.argv[1:]
prefix = "uebench.application.standard_modules."
assert not any(name.startswith(prefix) for name in sys.modules)
assert get_standard_module("gb-29446-2019") is None
assert get_standard_module("gb-30185-2013") is None

module = get_standard_module(standard_id)
assert (module.STANDARD_ID, module.MODE) == (standard_id, mode)
assert {name for name in sys.modules if name.startswith(prefix)} == {prefix + module_name}
blocked = ("PySide6", "sqlite3", "sqlalchemy", "uebench.ui", "uebench.infrastructure")
assert not {name for name in sys.modules if name.startswith(blocked)}
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, standard_id, module_name, mode],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_aluminum_trial_uses_registered_rules_and_calculator(monkeypatch):
    standard = definition("gb-30185-2025")
    module = get_standard_module(standard.id)
    assert adapter_for(standard.id) is module.TRIAL_ADAPTER
    load = Mock(wraps=module.load_trial_rules)
    calculate = Mock(wraps=module.assess_industry)
    monkeypatch.setattr(module, "load_trial_rules", load)
    monkeypatch.setattr(module, "assess_industry", calculate)

    row = "decorative-hot-press"
    with pytest.raises(ValueError, match="先核对"):
        assess(standard, row, {row: {"value": "3000"}}, confirmed=False)
    assert load.call_count == 0
    exact = assess(standard, row, {row: {"value": "3000"}}, confirmed=True)
    above = assess(standard, row, {row: {"detail": {"energy": "3000.0000001", "output": "10000"}}},
                   confirmed=True)
    assert calculate.call_count == 3 and load.call_count == 2
    assert (exact.results[0].actual, exact.results[0].grade) == ("3000", "2级")
    assert (above.results[0].actual, above.results[0].grade, above.results[0].input_mode) == (
        "3000.0000001", "3级", "detail",
    )
    assert exact.rule_revision == above.rule_revision == load_rules(standard)[1]
    assert IndustrySnapshot.model_validate_json(above.model_dump_json()) == above


def test_cement_trial_keeps_request_and_result_in_same_snapshot(monkeypatch):
    standard = definition("gb-16780-2021")
    module = get_standard_module(standard.id)
    calculate = Mock(wraps=module.assess)
    monkeypatch.setattr(module, "assess", calculate)
    request = EvaluationRequest(
        evaluation_date=date(2026, 11, 1), standard_id=standard.id, product_id="cement-assessment",
        input_mode=InputMode.DETAIL, inputs={}, notes="核算周期：10月",
        cement_lines=[CementLineInput(
            line_id="grinding", line_name="粉磨线", production_mode="purchased_clinker_grinding",
            inputs={
                "cement.production_t": InputValue(value="1000"),
                "cement.preparation_electricity_kwh": InputValue(value="29000"),
            },
        )],
    )

    trial = assess_cement(standard, request)
    calculate.assert_called_once_with(standard, request)
    metric, = trial.results
    assert (metric.label, metric.actual, metric.grade) == ("粉磨线", "29", "2级")
    saved = trial.calculation_record
    assert saved["request"] == request.model_dump(mode="json")
    assert saved["result"]["rule_revision"] == 3
    assert saved["result"]["rule_snapshot_sha256"] == trial.rule_revision
    assert trial.build_identity is not None
    assert saved["result"]["numeric_behavior_version"] == trial.numeric_behavior_version


def test_formal_flow_uses_coke_operations_and_blocks_unapproved_trials(monkeypatch):
    request, standard = sample()
    module = get_standard_module(standard.id)
    operations = module.RECORD_OPERATIONS
    calculate = Mock(wraps=operations.calculate)
    validate = Mock(wraps=operations.validate)
    report = Mock(wraps=operations.report)
    monkeypatch.setattr(module, "RECORD_OPERATIONS",
                        replace(operations, calculate=calculate, validate=validate, report=report))
    resolve = Mock(return_value=standard)
    save = Mock()
    service = EvaluationService(SimpleNamespace(get_for_evaluation=resolve), SimpleNamespace(save=save))

    for trial_id in ("gb-21252-2023", "gb-30185-2025"):
        with pytest.raises(ValueError, match="不能用该标准形成正式评价记录"):
            service.evaluate(request.model_copy(update={"standard_id": trial_id}))
    resolve.assert_not_called()
    save.assert_not_called()

    result = service.evaluate(request)
    calculate.assert_called_once_with(request, standard)
    validate.assert_called_once_with(request, result, standard)
    save.assert_called_once_with(request, result, standard)
    assert (result.results[0].actual_value, result.results[0].grade) == (111, Grade.LEVEL_1)

    view = build_report_view(request, result, standard)
    report.assert_called_once_with(request, result, standard)
    assert view.record_id == result.evaluation_id
    calculate.assert_called_once()


def test_formal_service_rejects_coke_payload_with_another_standard():
    coke_request, _ = sample()
    standard = definition("gb-29446-2019")
    request = coke_request.model_copy(update={"standard_id": standard.id})
    resolve = Mock(return_value=standard)
    save = Mock()
    service = EvaluationService(SimpleNamespace(get_for_evaluation=resolve), SimpleNamespace(save=save))

    for entry in (service.preview, service.evaluate):
        with pytest.raises(ValueError, match="焦炭输入载荷与所选标准不一致"):
            entry(request)

    assert resolve.call_count == 2
    save.assert_not_called()
