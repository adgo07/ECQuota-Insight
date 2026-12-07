"""Collect a byte-accurate repository inventory and evidence-linked text candidates."""
from __future__ import annotations

import ast
import argparse
from collections import Counter
import csv
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tokenize
from io import StringIO


BASE = "fc462c74a155e5695da9169c704c36e11bbe9251"
ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent

TEXT_SUFFIXES = {
    ".cmd", ".html", ".ini", ".isl", ".iss", ".json", ".lock", ".mako", ".md",
    ".pem", ".ps1", ".py", ".spec", ".svg", ".toml", ".txt", ".yaml", ".yml",
}
TEXT_NAMES = {".gitattributes", ".gitignore"}
BINARY_SUFFIXES = {".ico", ".jpg", ".pdf", ".png", ".uebench", ".xlsx", ".zip"}
HUMAN_FILES = {
    "docs/用户手册.md", "docs/安装与快速开始.md", "docs/安装与发布说明-0.2.0.md",
    "docs/交付清单-0.2.0.md", "tools/source_review/README.md",
}
AGENT_FILES = {
    "AGENTS.md", "docs/统一判定规范.md", "knowledge/README.md", "PLATFORM_BASELINE.md",
    "standards/mappings/README.md", "standards/mappings/templates/标准映射表模板.md",
}
MIXED_FILES = {
    "README.md", "TASK_STATE.md", "HANDOFF.md", "STANDARD_ISSUES_REGISTER.md", "参考标准开发路线.md",
    "docs/仓库使用说明.md", "standards/development/README.md", "standards/mappings/INDEX.md", "tools/README.md",
}

KEYWORD = re.compile(
    r"必须|不得|禁止|务必|严禁|不允许|只允许|只能|只须|应当|应先|须(?:先|由|保留|在|用|记|标)|"
    r"唯一|默认|至少|优先|先(?:查|读|核|验|写|保留|登记|对照|确认|说明|判|建|记录)|"
    r"不要|不可|不能|需(?:要|经|保留|确认|核对|校验)|按需|不(?:得|再|依赖|默认|进入|开放|纳入|包含|覆盖|修改|改写|要求|合并|删除)|"
    r"(?<![\w-])(?:MUST(?: NOT)?|SHOULD(?: NOT)?|REQUIRED|PROHIBITED|MAY|READONLY|READ-ONLY)(?![\w-])"
)
TARGET = re.compile(r"Agent|AGENTS\.md|SKILL\.md|Codex|执行治理|开发维护|维护者|开发者|AI 辅助|AI 不得|开发任务|新任务|开工前|提交前|发布前|验收前|现行批准映射|代码结构", re.I)
HISTORIC = re.compile(r"历史|当时|早期|旧版|上一正式|Previous Release|阶段记录|已结束|隔离结项|已废止|原口径|\bLEGACY\b", re.I)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
ITEM = re.compile(r"^\s{0,20}(?:[-*+]\s+|\d+[.)、]\s*|[>│|])")


class Blobs:
    def __enter__(self):
        self.git = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        return self

    def __exit__(self, *_):
        self.git.stdin.close()
        self.git.stdout.close()
        if self.git.wait() != 0:
            raise RuntimeError("git cat-file --batch failed")

    def read(self, oid: str, expected: int) -> bytes:
        assert self.git.stdin and self.git.stdout
        self.git.stdin.write(f"{oid}\n".encode("ascii"))
        self.git.stdin.flush()
        header = self.git.stdout.readline().decode("ascii").strip().split()
        if header != [oid, "blob", str(expected)]:
            raise ValueError(f"Blob header mismatch: {header}")
        blob = self.git.stdout.read(expected)
        if len(blob) != expected or self.git.stdout.read(1) != b"\n":
            raise ValueError(f"Blob size mismatch: {oid}")
        return blob


def tree(commit: str):
    raw = subprocess.check_output(["git", "ls-tree", "-r", "-l", "-z", "--full-tree", commit], cwd=ROOT)
    for record in filter(None, raw.split(b"\0")):
        metadata, path = record.split(b"\t", 1)
        mode, kind, oid, size = metadata.decode("ascii").split()
        yield path.decode("utf-8"), mode, kind, oid, int(size) if kind == "blob" else None


def role(path: str) -> str:
    file = PurePosixPath(path)
    if file.name.upper() in {"AGENTS.MD", "SKILL.MD"} or path.startswith((".agents/", ".codex/")):
        return "AGENT_ENTRY"
    if path in AGENT_FILES:
        return "DEVELOPMENT_NORM"
    if path in MIXED_FILES:
        return "MIXED_GOVERNANCE"
    if path in HUMAN_FILES:
        return "HUMAN_GUIDE"
    if file.suffix in BINARY_SUFFIXES:
        return "SIGNED_OR_BINARY_ASSET" if file.suffix in {".uebench", ".pdf", ".xlsx", ".zip"} else "IMAGE"
    if path.startswith(("docs/history/", "docs/audits/")) or path == "docs/验收记录.md":
        return "HISTORICAL_EVIDENCE"
    if path.startswith(("standards/development/scope-63/", "standards/development/scope-65/", "standards/development/scope-47-confirmation/")):
        return "HISTORICAL_SNAPSHOT"
    if path.startswith("standards/mappings/"):
        if file.suffix == ".json":
            return "MAPPING_CASE_DATA"
        if file.name == "README.md":
            return "MAPPING_ENTRY_MIXED"
        return "BUSINESS_MAPPING_MIXED"
    if path.startswith(("docs/governance/", "docs/golden/", "docs/ui/")):
        return "DESIGN_OR_EVIDENCE_MIXED"
    if path == "platform-lock.json":
        return "PLATFORM_TRUTH"
    if path.startswith(("data/definitions/", "release/", "standards/development/")) or path in {"data/delivery-scope.json", "data/standard-replacements.json"}:
        return "DOMAIN_DATA_OR_INDEX" if file.suffix == ".json" else "MIXED_GOVERNANCE"
    if path.startswith("tests/"):
        return "TEST_OR_FIXTURE"
    if path.startswith((".github/", "scripts/", "packaging/")) or file.suffix in {".ps1", ".cmd", ".spec", ".toml", ".ini", ".lock"} or file.name in TEXT_NAMES:
        return "EXECUTABLE_POLICY"
    if file.suffix == ".py" or file.suffix == ".mako":
        return "IMPLEMENTATION"
    if file.suffix in {".pem", ".svg"}:
        return "RUNTIME_RESOURCE"
    if file.suffix in {".md", ".html", ".txt"}:
        return "SUPPORT_PROSE"
    return "OTHER"


def git_lines(content: str) -> list[str]:
    # Git line anchors split at LF. Other Unicode separators are document content.
    lines = content.split("\n")
    if not lines[-1]:
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def normal_units(lines: list[str]):
    section = ""
    start = None
    end = None
    fence = None
    for number, line in enumerate(lines, 1):
        if fence:
            marker = FENCE.match(line)
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                yield start, number, section, "fence"
                start, end, fence = None, None, None
            continue
        mark = FENCE.match(line)
        heading = HEADING.match(line)
        if not line.strip() or mark or heading or ITEM.match(line):
            if start is not None:
                yield start, end, section, "prose"
                start, end = None, None
        if mark:
            start, fence = number, mark[1]
        elif heading:
            section = heading[2]
        elif line.strip():
            if start is None:
                start = number
            end = number
    if start is not None:
        yield start, len(lines) if fence else end, section, "fence" if fence else "prose"


def python_units(content: str):
    """Only explicit reader-directed prose in Python is a text candidate."""
    try:
        token_lines = tokenize.generate_tokens(StringIO(content).readline)
        for token in token_lines:
            if token.type == tokenize.COMMENT:
                yield token.start[0], token.end[0], "", "comment"
        code = ast.parse(content)
        for node in ast.walk(code):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node, clean=False):
                value = node.body[0]
                yield value.lineno, value.end_lineno, "", "docstring"
    except (IndentationError, SyntaxError, tokenize.TokenError) as exc:
        raise ValueError(f"Cannot scan Python: {exc}") from exc


def units(path: str, content: str):
    suffix = PurePosixPath(path).suffix
    lines = git_lines(content)
    if suffix == ".py":
        return python_units(content)
    if suffix == ".md" or suffix == ".txt":
        return normal_units(lines)
    if suffix in {".json", ".svg", ".pem"}:
        return ()  # Parsed as structured rules/data or runtime resources, not free prose.
    return ((number, number, "", "line") for number, line in enumerate(lines, 1) if line.strip())


def context(path: str, path_role: str, start: int, section: str, unit: str) -> str:
    if path == "STANDARD_ISSUES_REGISTER.md" and start >= 44:
        return "ISSUE_EVIDENCE_OR_DECISION"
    if path_role in {"HISTORICAL_EVIDENCE", "HISTORICAL_SNAPSHOT"} or HISTORIC.search(section):
        return "HISTORICAL_CONTEXT"
    if path_role == "HUMAN_GUIDE":
        return "HUMAN_PROCEDURE"
    if path_role in {"MAPPING_ENTRY_MIXED", "BUSINESS_MAPPING_MIXED"}:
        return "CHECK_BUSINESS_TRUTH_OR_MAINTENANCE"
    if path_role == "DESIGN_OR_EVIDENCE_MIXED":
        return "CHECK_DESIGN_OR_EVIDENCE"
    if unit in {"line", "comment", "docstring"} and path_role in {"IMPLEMENTATION", "TEST_OR_FIXTURE", "EXECUTABLE_POLICY"}:
        return "CHECK_EXECUTABLE_TEXT"
    return "CHECK_AGENT_INSTRUCTION"


def write_tsv(path: Path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def build(commit: str, output: Path):
    inventory = []
    screen = []
    sources = {}
    with Blobs() as blobs:
        for path, mode, kind, oid, size in tree(commit):
            file = PurePosixPath(path)
            path_role = role(path)
            is_text = file.suffix in TEXT_SUFFIXES or file.name in TEXT_NAMES
            if is_text and kind != "blob":
                raise ValueError(path)
            text_lines = ""
            count = 0
            if is_text:
                data = blobs.read(oid, size)
                try:
                    content = data.decode("utf-8-sig")
                    encoding = "UTF-8-BOM" if data.startswith(b"\xef\xbb\xbf") else "UTF-8"
                except UnicodeDecodeError:
                    if path != "packaging/ChineseSimplified.isl":
                        raise
                    content, encoding = data.decode("gb18030"), "GB18030"
                if "\0" in content:
                    raise ValueError(f"NUL byte in apparent text: {path}")
                lines = git_lines(content)
                sources[path] = (oid, lines)
                text_lines = len(lines)
                for start, end, section, unit in sorted(units(path, content)):
                    text = "\n".join(lines[start - 1:end]).strip()
                    keywords = sorted(set(KEYWORD.findall(text)))
                    target = bool(TARGET.search(text))
                    if unit in {"comment", "docstring"} and file.suffix == ".py" and not target:
                        continue
                    structural = path_role in {"AGENT_ENTRY", "DEVELOPMENT_NORM", "MIXED_GOVERNANCE"}
                    if not (keywords or target or structural):
                        continue
                    count += 1
                    screen.append((path, oid, start, end, path_role, context(path, path_role, start, section, unit), section,
                                   unit, "、".join(keywords), text.replace("\r", "\\r")))
                state = "STRUCTURED_OR_RESOURCE" if file.suffix in {".json", ".svg", ".pem"} else "LEXICAL_SCREEN"
            elif file.suffix in BINARY_SUFFIXES:
                encoding, state = "", "BINARY_NOT_PARSED"
            else:
                encoding, state = "", "UNKNOWN_NOT_PARSED"
            inventory.append((path, kind, mode, oid, size, file.suffix, path_role, state, encoding, text_lines, count))
    write_tsv(output / "inventory.tsv", ("path", "git_type", "git_mode", "blob_oid", "blob_bytes", "suffix", "role", "scan_mode", "encoding", "text_lines", "candidate_units"), inventory)
    counts = Counter(row[7] for row in inventory)
    print(f"{commit}: {len(inventory)} paths, {sum(row[4] for row in inventory if row[4] is not None)} bytes, {len(screen)} screened candidates; {dict(counts)}")
    return sources, screen


def line_ranges(label: str, last: int) -> list[tuple[int, int]]:
    spans = []
    for part in label.split(","):
        low, _, high = part.partition("-")
        start, end = int(low), int(high or low)
        if not 1 <= start <= end <= last:
            raise ValueError(f"Line range {part} exceeds the source ({last} lines)")
        spans.append((start, end))
    return spans


def export_rules(sources, review_paths: list[Path], output: Path):
    classifications = {"DUPLICATE", "MECHANIZABLE", "JUDGMENT"}
    statuses = {"ENFORCED", "PARTIAL", "GAP", "HUMAN", "OBSOLETE", "CONFLICT"}
    rows = []
    errors = []
    review_records = ((path, number, line) for path in review_paths
                      for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1)
                      if line.strip() and not line.lstrip().startswith("#"))
    for review_path, line_number, line in review_records:
        columns = [item.strip() for item in line.split("|")]
        path, labels, classification, status, statement, evidence, note = columns
        try:
            if classification not in classifications or status not in statuses:
                raise ValueError(f"Unknown classification or status: {classification} {status}")
            oid, source = sources[path]
            spans = line_ranges(labels, len(source))
            quotations = ["\n".join(source[lo - 1:hi]) for lo, hi in spans]
            if not all(quote.strip() for quote in quotations):
                raise ValueError("Empty source quotation")
            for item in evidence.split("; "):
                file, _, evidence_range = item.partition(":")
                if file in {"data/definitions"}:
                    if not any(name.startswith(file + "/") for name in sources):
                        raise KeyError(file)
                elif file not in sources:
                    raise KeyError(file)
                elif evidence_range:
                    line_ranges(evidence_range, len(sources[file][1]))
            rows.append((f"ECQ-CTX-{len(rows) + 1:03d}", path, oid, labels, role(path), classification, status,
                         statement, evidence, note, json.dumps("\n[…]\n".join(quotations), ensure_ascii=False)))
        except (KeyError, ValueError) as exc:
            errors.append(f"{review_path.name}:{line_number} [{path}]: {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    write_tsv(output / "rules.tsv", ("finding_id", "path", "blob_oid", "source_lines", "role", "classification",
              "baseline_status", "statement", "evidence", "remaining_boundary", "source_text"), rows)
    print(f"{len(rows)} reviewed statements; {dict(Counter(row[5] for row in rows))}; {dict(Counter(row[6] for row in rows))}")
    return rows


ISSUE_OR_USER_TARGET = re.compile(r"(?:Agent|AGENTS\.md|SKILL\.md|Codex|AI[ 　]*(?:不|需|必|规则|治理)|开工前|执行治理)", re.I)
AGENTS_FACT_RANGES = ((7, 17), (25, 29), (132, 144), (188, 192), (207, 219), (233, 233))


def rule_locator_index(rules, sources):
    covered = {}
    for finding, path, _, labels, *_ in rules:
        _, lines = sources[path]
        slots = covered.setdefault(path, {})
        for start, end in line_ranges(labels, len(lines)):
            for number in range(start, end + 1):
                slots.setdefault(number, []).append(finding)
    return covered


def exclusion_index(sources, annotation_paths):
    index = {}
    for annotations in annotation_paths:
        for line_number, row in enumerate(annotations.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not row.strip() or row.lstrip().startswith("#"):
                continue
            try:
                path, label, reason = (piece.strip() for piece in row.split("|", 2))
                _, lines = sources[path]
                ranges = [(1, len(lines))] if label == "*" else line_ranges(label, len(lines))
                if not reason:
                    raise ValueError("missing rationale")
                indexed = index.setdefault(path, {})
                for start, end in ranges:
                    for number in range(start, end + 1):
                        indexed.setdefault(number, []).append(reason)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{annotations.name}:{line_number}: {exc}") from exc
    return index


def dispose_candidate(candidate, index, exclusions):
    path, _, start, end, _, contextual_role, _, unit, keywords, original = candidate
    slots = index.get(path, {})
    span = range(start, end + 1)
    identifiers = sorted({finding for number in span for finding in slots.get(number, ())})
    refs = ",".join(identifiers)
    excluded = exclusions.get(path, {})
    reasons = "；".join(sorted({reason for number in span for reason in excluded.get(number, ())}))
    if identifiers and all(number in slots or number in excluded for number in span):
        detail = "已核对源段，执行声明见 rules.tsv。"
        if reasons:
            detail += "其他内容：" + reasons
        return "REVIEWED_RULE", refs, detail
    if not identifiers and all(number in excluded for number in span):
        return "EXCLUDED_CONTEXT", "", reasons
    if identifiers:
        return "PENDING_REVIEW", refs, "仅与已分类源行部分重叠，未将该块剩余文字自动归类。"
    if path == "AGENTS.md" and any(start >= low and end <= high for low, high in AGENTS_FACT_RANGES):
        return "EXCLUDED_CONTEXT", "", "仓库、产品、版本、锁定或偏差状态的事实或引用，未附独立 Agent 行动义务。"
    if re.fullmatch(r"[\s*]*(?:规则|不得|顺序|依据|本仓相关要点|已关闭|仍 OPEN)[\s*：:]*(?:\([^)]*\)|（[^）]*）)?", original):
        return "EXCLUDED_CONTEXT", "", "段落的引导语，独立义务在下方条目。"
    if unit == "prose" and original.startswith("|") and (re.search(r"^\|(?:\s*:?-{3,}:?\s*\|)+$", original) or re.fullmatch(r"\|[^\n]+\|", original) and re.search(r"\|\s*(?:字段|项目|文件|状态|检查|标准|类型代码|用途|能力)\s*\|", original)):
        if not keywords and not ISSUE_OR_USER_TARGET.search(original):
            return "EXCLUDED_CONTEXT", "", "表头、分隔行或导航横栏，无唯一执行约束。"
    directed_at_agent = bool(ISSUE_OR_USER_TARGET.search(original))
    if contextual_role == "HISTORICAL_CONTEXT":
        return "EXCLUDED_CONTEXT", "", "位于明确归档目录或历史段落，历史原文和证据可按需查阅。"
    if contextual_role == "HUMAN_PROCEDURE" and not directed_at_agent:
        return "EXCLUDED_CONTEXT", "", "人用操作手册或独立工具说明，照常保留。"
    if contextual_role == "ISSUE_EVIDENCE_OR_DECISION" and not directed_at_agent:
        return "EXCLUDED_CONTEXT", "", "独立标准问题事实、软件决定或其定位证据，保留作为该问题真值来源。"
    if contextual_role == "CHECK_BUSINESS_TRUTH_OR_MAINTENANCE":
        return "PENDING_REVIEW", "", "映射同时承载业务事实、软件决定和维护说明，需判定本段实际作用。"
    if contextual_role == "CHECK_DESIGN_OR_EVIDENCE":
        return "PENDING_REVIEW", "", "设计拟议项、历史证据及有效执行前提混合，以实际采用与验收身份区分。"
    if contextual_role == "CHECK_EXECUTABLE_TEXT":
        return "PENDING_REVIEW", "", "代码注释、配置或脚本文案可能用于维护说明，须区分真实机器执行约束。"
    return "PENDING_REVIEW", "", "已定位源行，尚未人工判定属于 Agent 规则、当前业务事实、状态或导航。"


def export_candidates(sources, screen, rules, exclusions, output):
    index = rule_locator_index(rules, sources)
    rows = [(*candidate[:-1], json.dumps(candidate[-1], ensure_ascii=False),
             *dispose_candidate(candidate, index, exclusions)) for candidate in screen]
    write_tsv(output / "candidates.tsv", ("path", "blob_oid", "line_from", "line_to", "role", "candidate_context",
              "heading", "unit", "matched_words", "source_text", "disposition", "related_rule_ids", "reason"), rows)
    result = Counter(row[-3] for row in rows)
    pending_contexts = Counter(row[5] for row in rows if row[-3] == "PENDING_REVIEW")
    print(f"Candidate dispositions: {dict(result)}; pending by context: {dict(pending_contexts)}")
    return result["PENDING_REVIEW"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", default=BASE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--require-reviewed", action="store_true", help="Fail if any indexed candidate is still pending")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sources, screen = build(args.commit, args.output)
    if args.commit == BASE:
        review_paths = [OUTPUT / "reviewed.txt", *sorted(OUTPUT.glob("reviewed-*.txt"))]
        rules = export_rules(sources, review_paths, args.output)
        exclusions = exclusion_index(sources, sorted(OUTPUT.glob("exclusions-*.txt")))
    else:
        rules, exclusions = [], {}
    pending = export_candidates(sources, screen, rules, exclusions, args.output)
    if args.require_reviewed and pending:
        parser.error(f"{pending} candidates still require review")


if __name__ == "__main__":
    main()
