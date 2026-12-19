from __future__ import annotations

from pathlib import Path
import re

import pytest


REGISTER = Path(__file__).resolve().parents[1] / "STANDARD_ISSUES_REGISTER.md"
IDENTIFIER = re.compile(r"ECQ-STD-[A-Z][A-Z0-9]*-[0-9]{3}")
PRIMARY_HEADING = re.compile(r"###\s+(ECQ-STD-[^\s（(]+)")
ISSUE_TYPES = {"TYPO", "AMBIGUITY", "CONFLICT", "MISSING", "TERM", "REFERENCE", "IMPLEMENTATION"}
ISSUE_STATUSES = {"OPEN", "PROVISIONAL", "RESOLVED"}


def register_errors(text: str) -> list[str]:
    """Check declared IDs and fields while leaving quoted historical decisions intact."""
    errors = []
    declared: dict[str, int] = {}
    current_issue = None
    summarized = False
    in_historical_excerpt = False

    def declare(identifier: str, line_number: int) -> None:
        if not IDENTIFIER.fullmatch(identifier):
            errors.append(f"第 {line_number} 行的问题编号格式无效：{identifier}")
        elif identifier in declared:
            errors.append(f"第 {line_number} 行重复登记 {identifier}，首次见第 {declared[identifier]} 行")
        else:
            declared[identifier] = line_number

    for line_number, line in enumerate(text.splitlines(), 1):
        if line.startswith(("## ", "### ")):
            heading = PRIMARY_HEADING.match(line)
            current_issue = heading[1] if heading else None
            summarized = False
            in_historical_excerpt = False
            if current_issue is not None:
                declare(current_issue, line_number)
            continue
        if line.startswith("#### "):
            in_historical_excerpt = "原核验记录" in line or "历史" in line
            continue
        if in_historical_excerpt or not line.startswith("|"):
            continue
        columns = line.strip().strip("|").split("|")
        if len(columns) < 2:
            continue
        label, value = (item.strip().replace("`", "") for item in columns[:2])
        if label.startswith("ECQ-STD-"):
            if label == current_issue and not summarized:
                # Some current entries repeat their heading ID in one summary row.
                summarized = True
            else:
                declare(label, line_number)
        elif current_issue is not None and label in {"问题类型", "类型"}:
            types = {part.strip() for part in value.split("/")}
            if types - ISSUE_TYPES:
                errors.append(f"第 {line_number} 行 {current_issue} 的问题类型无效：{value}")
        elif current_issue is not None and (label == "状态" or label.startswith("状态 /")):
            status = re.match(r"[A-Z]+(?=$|[\s（(/；;])", value)
            if status is None or status[0] not in ISSUE_STATUSES:
                errors.append(f"第 {line_number} 行 {current_issue} 的问题状态无效：{value}")
    if not declared:
        errors.append("标准问题台账未识别到现行登记条目")
    return errors


def test_standard_issue_register_has_unique_current_ids_and_declared_codes():
    assert register_errors(REGISTER.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(("extra", "expected"), [
    ("## 简式台账\n| ECQ-STD-GB12345-001 | 原文摘要 |", "重复登记"),
    ("| ECQ-STD-GB12345-12 | 原文摘要 |", "编号格式无效"),
    ("| 问题类型 | `MISSING / APPROVED` |", "类型无效"),
    ("| 状态 / 日期 | `APPROVED` / 2026-12-07 |", "状态无效"),
])
def test_register_check_rejects_invalid_current_declarations(extra, expected):
    text = f"### ECQ-STD-GB12345-001\n| ECQ-STD-GB12345-001 | 原文摘要 |\n{extra}"
    assert any(expected in error for error in register_errors(text))


def test_register_check_accepts_historical_ids_and_a_summary_under_its_own_heading():
    text = """\
### ECQ-STD-GB12345-001
| ECQ-STD-GB12345-001 | 原文摘要 |
| 问题类型 | `MISSING / AMBIGUITY` |
| 状态 / 登记日 | `OPEN`（待确认） / 2026-12-07 |
#### 原核验记录 · ECQ-STD-GB12345-002
| 问题类型 | 待复核 |
| 状态 | 当时尚未分类 |
### ECQ-STD-GB12345-002（当前条目）
| 状态 | `RESOLVED` |
"""
    assert register_errors(text) == []
