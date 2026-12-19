"""检查新提交是否同时改动既有选煤 Golden 预期与正式计算函数。"""
from __future__ import annotations

import argparse
import ast
from pathlib import Path
import json
import re
import subprocess
import sys


GOLDEN = "tests/golden/gb29446_product_golden_v1.json"
CALCULATION_FUNCTIONS = {
    "src/uebench/domain/engine.py": frozenset({
        "ConditionEvaluator._equal", "ConditionEvaluator.evaluate", "ExpressionEvaluator.evaluate",
        "EvaluationEngine.__init__", "EvaluationEngine.evaluate", "EvaluationEngine._evaluate_authoritative",
        "EvaluationEngine._validate_inputs", "EvaluationEngine._evaluate_indicator",
        "EvaluationEngine.evaluate_threshold_set",
    }),
    "src/uebench/domain/grading.py": frozenset({"grade_value"}),
    "src/uebench/domain/numeric.py": frozenset({"NumericProfile.decimal_context"}),
}


def _git(workspace: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(workspace), *args], check=True, capture_output=True,
    ).stdout


def _existing_value_changed(previous: object, current: object) -> bool:
    if isinstance(previous, dict) and isinstance(current, dict):
        return any(key not in current or _existing_value_changed(value, current[key])
                   for key, value in previous.items())
    return previous != current


def _existing_expected_changes(workspace: Path, parent: str, commit: str) -> list[str]:
    def cases(revision: str) -> dict:
        fixture = json.loads(_git(workspace, "show", f"{revision}:{GOLDEN}"))
        return {case["case_id"]: case["expected"] for case in fixture["cases"]}

    previous, current = cases(parent), cases(commit)
    return sorted(case_id for case_id in previous.keys() & current.keys()
                  if _existing_value_changed(previous[case_id], current[case_id]))


def _function_fingerprints(source: bytes, names: frozenset[str]) -> dict[str, str]:
    selected = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef):
            members = ((f"{node.name}.{member.name}", member) for member in node.body if isinstance(member, ast.FunctionDef))
        elif isinstance(node, ast.FunctionDef):
            members = ((node.name, node),)
        else:
            continue
        for name, function in members:
            if name in names:
                if ast.get_docstring(function, clean=False) is not None:
                    function.body = function.body[1:]
                selected[name] = ast.dump(function, include_attributes=False)
    return selected


def find_mixed_commits(workspace: Path, base: str, head: str) -> list[tuple[str, list[str], list[str]]]:
    if not all(re.fullmatch(r"[0-9a-fA-F]{40}", commit) for commit in (base, head)):
        raise ValueError("基线和 PR 提交必须使用完整 Git SHA。")
    commits = _git(workspace, "rev-list", "--no-merges", "--parents", f"{base}..{head}").decode("ascii")
    mixed = []
    for line in commits.splitlines():
        commit, *parents = line.split()
        if not parents:
            continue
        parent = parents[0]
        changed = set(_git(
            workspace, "diff", "--name-only", "--diff-filter=M", "-z", parent, commit, "--",
            GOLDEN, *CALCULATION_FUNCTIONS,
        ).decode("utf-8").split("\0"))
        calculation_paths = changed & CALCULATION_FUNCTIONS.keys()
        if GOLDEN not in changed or not calculation_paths:
            continue
        cases = _existing_expected_changes(workspace, parent, commit)
        if not cases:
            continue
        algorithms = []
        for path in sorted(calculation_paths):
            names = CALCULATION_FUNCTIONS[path]
            previous = _function_fingerprints(_git(workspace, "show", f"{parent}:{path}"), names)
            current = _function_fingerprints(_git(workspace, "show", f"{commit}:{path}"), names)
            algorithms.extend(f"{path}::{name}" for name in sorted(previous.keys() | current.keys())
                              if previous.get(name) != current.get(name))
        if algorithms:
            mixed.append((commit, cases, algorithms))
    return mixed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="PR 基线完整提交 SHA")
    parser.add_argument("--head", required=True, help="PR 头完整提交 SHA")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        mixed = find_mixed_commits(args.workspace, args.base, args.head)
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f"无法检查选煤 Golden 提交：{exc}", file=sys.stderr)
        return 2
    for commit, cases, algorithms in mixed:
        print(f"{commit} 同时改动既有选煤 Golden 预期与正式计算，请拆分提交。", file=sys.stderr)
        print(f"  用例：{', '.join(cases)}", file=sys.stderr)
        print(f"  计算函数：{', '.join(algorithms)}", file=sys.stderr)
    return int(bool(mixed))


if __name__ == "__main__":
    raise SystemExit(main())
