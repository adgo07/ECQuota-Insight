from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools.check_golden_commit_separation import GOLDEN, find_mixed_commits


ROOT = Path(__file__).resolve().parents[1]
GRADING = "src/uebench/domain/grading.py"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def put(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def golden(root: Path, first: str = "1.01", *, new_case: bool = False) -> None:
    cases = [{"case_id": "existing", "expected": {"actual_value": first}}]
    if new_case:
        cases.append({"case_id": "new", "expected": {"actual_value": "2.00"}})
    put(root, GOLDEN, json.dumps({"cases": cases}))


def commit(root: Path) -> str:
    git(root, "add", ".")
    git(root, "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "ECQuota Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    golden(tmp_path)
    put(tmp_path, GRADING, "def grade_value(x):\n    return x <= 1\n")
    return tmp_path, commit(tmp_path)


def test_mixed_existing_expectation_and_formal_calculation_fail(repository):
    root, base = repository
    golden(root, "1.02")
    put(root, GRADING, "def grade_value(x):\n    return x < 1\n")
    head = commit(root)
    assert find_mixed_commits(root, base, head) == [(head, ["existing"], [f"{GRADING}::grade_value"])]
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/check_golden_commit_separation.py"),
         "--workspace", str(root), "--base", base, "--head", head],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert result.returncode == 1
    assert head in result.stderr and f"{GRADING}::grade_value" in result.stderr


def test_separate_golden_and_calculation_changes_pass(repository):
    root, base = repository
    golden(root, "1.02")
    commit(root)
    put(root, GRADING, "def grade_value(x):\n    return x < 1\n")
    assert find_mixed_commits(root, base, commit(root)) == []


def test_addition_of_golden_case_is_not_rewriting_existing_expectation(repository):
    root, base = repository
    golden(root, new_case=True)
    put(root, GRADING, "def grade_value(x):\n    return x < 1\n")
    assert find_mixed_commits(root, base, commit(root)) == []


def test_new_expected_field_is_not_rewriting_existing_expectation(repository):
    root, base = repository
    fixture = json.loads((root / GOLDEN).read_text(encoding="utf-8"))
    fixture["cases"][0]["expected"]["grade"] = 1
    put(root, GOLDEN, json.dumps(fixture))
    put(root, GRADING, "def grade_value(x):\n    return x < 1\n")
    assert find_mixed_commits(root, base, commit(root)) == []


def test_archives_other_calculators_and_unrelated_or_documentary_code_are_allowed(repository):
    root, base = repository
    golden(root, "1.02")
    put(root, "docs/history/golden-adjustment.md", "归档旧版证据")
    put(root, "src/uebench/domain/gb16780.py", "def cement(value):\n    return value * 2\n")
    put(root, GRADING, '''def grade_value(x):
    """仅改文档。"""
    return x <= 1  # 规则未改变


def unrelated_summary(value):
    return str(value)
''')
    assert find_mixed_commits(root, base, commit(root)) == []


def test_only_same_repository_pr_gate_checks_authored_golden_commits():
    text = (ROOT / ".github/workflows/pull-request-gate.yml").read_text(encoding="utf-8")
    assert "fetch-depth: 0" in text
    assert text.count("tools/check_golden_commit_separation.py") == 1
    step = text.split("- name: Keep existing coal Golden expectations independent of calculation changes", 1)[1].split("- uses:", 1)[0]
    assert "github.event_name == 'pull_request'" in step
    assert "github.base_ref == 'main'" in step
    assert "github.event.pull_request.head.repo.full_name == github.repository" in step
    assert "github.event.pull_request.head.sha" in step and "github.event.pull_request.base.sha" in step
