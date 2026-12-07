"""事后检查主试验转录中的重复读取和缺少原文依据的替换。"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path


REPLY_PREFIX = "Interface reply:\n"
READ_ERRORS = {"unavailable", "read budget reached", "closed"}
READ_ERROR_PREFIXES = ("[Errno ", "[WinError ", "'utf-8' codec", "invalid literal for int()")


@dataclass(frozen=True)
class Finding:
    code: str
    turn: int
    path: str
    detail: str
    edit: int | None = None


def _turns(transcript: object) -> Iterator[tuple[int, dict, str]]:
    if not isinstance(transcript, dict) or not isinstance(transcript.get("messages"), list):
        raise ValueError("需要主试验转录的 messages 列表")
    messages = transcript["messages"]
    if len(messages) < 2 or len(messages) % 2:
        raise ValueError("主试验转录缺少完整的消息对")
    for index, message in enumerate(messages):
        expected_role = "system" if index == 0 else "assistant" if index % 2 == 0 else "user"
        if (
            not isinstance(message, dict)
            or message.get("role") != expected_role
            or not isinstance(message.get("content"), str)
        ):
            raise ValueError(f"第 {index + 1} 条消息的角色或内容无效")

    for turn, index in enumerate(range(2, len(messages), 2), start=1):
        response = messages[index + 1]["content"]
        if not response.startswith(REPLY_PREFIX):
            raise ValueError(f"第 {turn} 轮缺少接口响应")
        try:
            request = json.loads(messages[index]["content"])
        except ValueError:
            # 模型可以发出无效 JSON。该轮在试验中未提供可用于定位的原文。
            continue
        if isinstance(request, dict):
            yield turn, request, response.removeprefix(REPLY_PREFIX)


def _observed_blocks(lines: dict[int, str]) -> list[str]:
    blocks: list[str] = []
    current: list[str] = []
    previous = 0
    for number, line in sorted(lines.items()):
        if current and number != previous + 1:
            blocks.append("\n".join(current))
            current = []
        current.append(line)
        previous = number
    if current:
        blocks.append("\n".join(current))
    return blocks


def _lint_edits(turn: int, edits: object, observed: dict[str, dict[int, str]]) -> Iterator[Finding]:
    if not isinstance(edits, list):
        return
    staged: dict[str, list[str]] = {}
    for edit_index, edit in enumerate(edits, start=1):
        if not isinstance(edit, dict) or not isinstance(path := edit.get("path"), str):
            continue
        old, new = edit.get("old"), edit.get("new")
        if path not in staged:
            staged[path] = _observed_blocks(observed.get(path, {}))
        blocks = staged[path]
        matches = [index for index, block in enumerate(blocks) if old and isinstance(old, str) and old in block]
        if not matches:
            yield Finding("ungrounded-replacement", turn, path, "此前返回的连续原文中找不到 old", edit_index)
            continue
        if len(matches) == 1 and isinstance(new, str):
            # 同一次提交按顺序暂存替换；失败后的下一次提交仍从原始观察开始。
            index = matches[0]
            if blocks[index].count(old) == 1:
                blocks[index] = blocks[index].replace(old, new, 1)


def lint_transcript(transcript: object) -> list[Finding]:
    """仅使用该会话截至各轮看到的接口返回，不读取工作树或查看试验条件。"""
    findings = []
    observed: dict[str, dict[int, str]] = {}
    read_requests: set[tuple[str, int, int]] = set()
    for turn, request, response in _turns(transcript):
        operation = request.get("op")
        if operation == "submit":
            findings.extend(_lint_edits(turn, request.get("edits"), observed))
            continue
        if operation != "read" or not isinstance(path := request.get("path"), str):
            continue
        try:
            start = max(1, int(request.get("line", 1)))
            count = min(160, int(request.get("lines", 120)))
        except (ValueError, TypeError, OverflowError):
            continue
        key = (path, start, count)
        repeated_request = key in read_requests
        read_requests.add(key)
        if not response or response in READ_ERRORS or response.startswith(READ_ERROR_PREFIXES):
            if repeated_request:
                findings.append(Finding("repeat-read", turn, path, "重复请求未返回新原文"))
            continue
        known = observed.setdefault(path, {})
        returned = dict(enumerate(response.split("\n"), start=start))
        if all(known.get(number) == line for number, line in returned.items()):
            findings.append(Finding("repeat-read", turn, path, "返回的全部行此前已读取"))
        known.update(returned)
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcripts", type=Path, nargs="+", metavar="主试验转录.json")
    args = parser.parse_args()
    report = []
    for path in args.transcripts:
        try:
            transcript = json.loads(path.read_text(encoding="utf-8"))
            findings = lint_transcript(transcript)
        except (OSError, ValueError) as exc:
            parser.exit(2, f"{path}: {exc}\n")
        report.append({"transcript": str(path), "findings": [asdict(finding) for finding in findings]})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(any(item["findings"] for item in report))


if __name__ == "__main__":
    raise SystemExit(main())
