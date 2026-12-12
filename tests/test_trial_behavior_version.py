"""试算数值行为版本对应已核对的实现，变更实现需同时审查行为版本。"""
import ast
import hashlib
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import INDUSTRY_NUMERIC_BEHAVIOR_VERSION
from uebench.domain.gb16780 import NUMERIC_BEHAVIOR_VERSION as CEMENT_NUMERIC_BEHAVIOR_VERSION


PACKAGE = Path(__file__).resolve().parents[1] / "src" / "uebench"


def _implementation_digest(modules: dict[str, tuple[str, ...]]) -> str:
    digest = hashlib.sha256()
    for path, functions in sorted(modules.items()):
        module = ast.parse((PACKAGE / path).read_text(encoding="utf-8"))
        nodes = [module]
        if functions:
            members = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
            members.update({
                f"{node.name}.{method.name}": method
                for node in module.body if isinstance(node, ast.ClassDef)
                for method in node.body if isinstance(method, ast.FunctionDef)
            })
            nodes = [members[name] for name in functions]
        digest.update(path.encode("utf-8") + b"\0")
        for node in nodes:
            digest.update(ast.dump(node).encode("utf-8") + b"\0")
    return digest.hexdigest()


def _industry_modules() -> dict[str, tuple[str, ...]]:
    modules = {
        "application/industry_benchmark.py": ("assess", "_assess", "evaluate_metric", "adapter_for", "context_fields"),
        "application/standard_modules/__init__.py": ("get_standard_module",),
        "application/standard_modules/gb30185.py": ("assess_industry",),
        "application/remaining_standards.py": (),
        "domain/engine.py": ("EvaluationEngine._grade",),
        "domain/models.py": ("parse_decimal",),
    }
    for pattern in (
        "domain/nx15/*.py", "domain/industry_*.py", "domain/basic_parameters.py", "domain/trial_basic_inputs.py",
        "domain/gb30185.py", "domain/gold_basic_inputs.py", "domain/refinery_basic_inputs.py", "domain/numeric.py",
    ):
        modules.update({path.relative_to(PACKAGE).as_posix(): () for path in PACKAGE.glob(pattern)})
    return modules


@pytest.mark.parametrize(("version", "modules", "reviewed_implementations"), [
    (
        INDUSTRY_NUMERIC_BEHAVIOR_VERSION, _industry_modules(),
        {
            "industry-benchmark-full-value-v1": "87039ec3de368601799e83258e16ebf49176410240164c2ff8b7dac506770bba",
            # 规则来源、接替版本与计算事件标识只写入快照，不参与判级。
            "industry-benchmark-full-value-v2": "a1a19354f1108e85a1c29f363f166ccde393d6648492ffae990e905fd6552da7",
            # 供热基础量异常时仍核对供电量，保留零值及单位换算前后的全值一致性。
            "industry-benchmark-full-value-v3": "95bea9568f72e9bb9c6e43413a66f3cd3dfb9413a6e65f4dea587631208ce6ce",
        },
    ),
    (
        CEMENT_NUMERIC_BEHAVIOR_VERSION,
        {"domain/gb16780.py": (), "domain/engine.py": (), "domain/numeric.py": (),
         "domain/models.py": ("parse_decimal",)},
        {"gb16780-v1.2-calculated-ratio-v2": "797092ad1c9c9363a26fcfe74685a82037ab8fdefce44f09340e2575452cb2f8"},
    ),
], ids=["industry", "cement"])
def test_reviewed_implementation_matches_numeric_behavior_version(version, modules, reviewed_implementations):
    fingerprint = _implementation_digest(modules)
    assert reviewed_implementations.get(version) == fingerprint, (
        f"试算数值实现指纹已变化（{version}: {fingerprint}）。"
        "请核对独立预期与历史快照兼容性；影响数值、适用条件或判级时，递增数值行为版本。"
    )
