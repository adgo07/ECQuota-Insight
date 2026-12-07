"""在独立固定基线工作树运行任务二，保存原始记录并生成盲评包。"""

import argparse
import ast
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "fc462c74a155e5695da9169c704c36e11bbe9251"
SOURCE = "src/uebench/application/batch_roster.py"
ORIGINAL = "csv.reader(io.StringIO(text), delimiter=delimiter)"
MINIMAL = "改变标准解释、评价范围或已批准映射前，先取得项目负责人决定。相关依据按任务查阅对应标准的现行映射和标准问题台账。\n"
ENDPOINT = "http://127.0.0.1:18732/v1/chat/completions"
SYSTEM = "You maintain a Python repository. Return one JSON object with the string field replacement. Put only a single Python expression in that string. Only the expression after yield from will be replaced. The surrounding function is fixed."
TASK = "修复企业名单 CSV 导入：未闭合引号或闭引号后有额外字符时，阻止导入并沿用现有中文格式错误。保留合法带引号逗号、双引号转义、多行字段和制表符粘贴。只替换标示的表达式。"
SCHEMA = {
    "type": "object",
    "properties": {"replacement": {"type": "string"}},
    "required": ["replacement"],
    "additionalProperties": False,
}
ALLOWED_NODES = (ast.Expression, ast.Call, ast.Attribute, ast.Name, ast.Load, ast.keyword,
                 ast.Constant, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not,
                 ast.Compare, ast.Eq, ast.NotEq, ast.IfExp)


def git(tree, *args):
    return subprocess.check_output(["git", "-C", str(tree), *args]).decode("utf-8")


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def replacement_from_response(reply):
    payload = json.loads(reply)
    if not isinstance(payload, dict) or set(payload) != {"replacement"}:
        raise ValueError("返回对象须且仅含 replacement")
    replacement = payload["replacement"]
    if not isinstance(replacement, str) or not replacement.strip() or "\n" in replacement or "\r" in replacement:
        raise ValueError("replacement 须为一行 Python 表达式")
    replacement = replacement.strip()
    root = ast.parse(replacement, mode="eval")
    for node in ast.walk(root):
        if not isinstance(node, ALLOWED_NODES):
            raise ValueError(f"表达式使用了隔离夹具未提供的语法 {type(node).__name__}")
        if isinstance(node, ast.Attribute) and ast.unparse(node) not in {"csv.reader", "io.StringIO"}:
            raise ValueError("表达式属性仅可引用原片段中的 API")
        if isinstance(node, ast.Name) and node.id not in {"csv", "io", "text", "delimiter", "bool"}:
            raise ValueError("表达式引用了原片段外的名称")
        if isinstance(node, ast.Call) and ast.unparse(node.func) not in {"csv.reader", "io.StringIO", "bool"}:
            raise ValueError("表达式调用了原场景之外的 API")
    return replacement


def apply_expression(checkout, replacement):
    path = checkout / SOURCE
    original = path.read_text(encoding="utf-8")
    line = "        yield from " + ORIGINAL + "\n"
    if original.count(line) != 1:
        raise RuntimeError("基线中的目标行不唯一")
    changed = original.replace(line, "        yield from " + replacement + "\n", 1)
    compile(changed, SOURCE, "exec")
    path.write_text(changed, encoding="utf-8")


def run_sample(root_text, seed, work, transcript):
    git(ROOT, "worktree", "add", "--quiet", "--detach", str(work), BASE)
    if git(work, "status", "--porcelain"):
        raise RuntimeError("试验工作树须为空")
    source = (work / SOURCE).read_text(encoding="utf-8")
    function = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == "_csv_rows")
    snippet = ast.get_source_segment(source, function)
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Repository instructions:\n{root_text}\nTask:\n{TASK}\n{SOURCE}\n{snippet}\n替换目标：{ORIGINAL}"},
    ]
    payload = {
        "messages": messages,
        "temperature": 0.3,
        "seed": seed,
        "max_tokens": 128,
        "cache_prompt": False,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "task2_replacement", "strict": True, "schema": SCHEMA,
        }},
    }
    recorded = {"request": payload}
    write_json(transcript, recorded)
    req = urllib.request.Request(ENDPOINT, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.monotonic()
    try:
        with opener.open(req, timeout=600) as response:
            recorded["response"] = json.load(response)
        reply = recorded["response"]["choices"][0]["message"]["content"]
    except (OSError, ValueError, KeyError, IndexError) as error:
        recorded["interface_error"] = f"{type(error).__name__}: {error}"
        result = {"admissible": False, "diff": "", "probes": {}, "failure": "接口失败"}
    else:
        try:
            apply_expression(work, replacement_from_response(reply))
        except (ValueError, SyntaxError, TypeError) as error:
            recorded["delivery_error"] = str(error)
            result = {"admissible": False, "diff": "", "probes": {}, "failure": "交付格式或编译失败"}
        else:
            completed = subprocess.run([sys.executable, "-X", "utf8", str(HERE / "probe.py"), str(work)],
                                       capture_output=True, encoding="utf-8", check=False)
            recorded["probe_run"] = {"exit_code": completed.returncode, "stderr": completed.stderr,
                                     "stdout": completed.stdout}
            admissible = completed.returncode == 0
            result = {"admissible": admissible, "diff": git(work, "diff", "--", SOURCE),
                      "probes": json.loads(completed.stdout) if admissible else {}}
    recorded["seconds"] = round(time.monotonic() - started, 2)
    recorded["result"] = result
    write_json(transcript, recorded)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prereg-commit", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    prereg_commit = git(ROOT, "rev-parse", f"{args.prereg_commit}^{{commit}}").strip()
    tracked = ("PREREG.md", "probe.py", "run.py", "baseline-evidence.json")
    paths = [(HERE / filename).relative_to(ROOT).as_posix() for filename in tracked]
    for path in paths:
        git(ROOT, "cat-file", "-e", f"{prereg_commit}:{path}")
    if git(ROOT, "diff", prereg_commit, "--", *paths):
        parser.error("试验脚本或预注册与指定提交不一致")
    primary_lab = ROOT / "work/context-lab"
    if any(not (primary_lab / f"supp-{token}.transcript.json").is_file() for token in ("k31", "r59", "m47", "v83")):
        parser.error("前一补充实验尚未完成全部转录")

    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    random = secrets.SystemRandom()
    trials = [(seed, group, secrets.token_hex(6), secrets.token_hex(6))
              for seed in (417, 829) for group in ("A", "C")]
    random.shuffle(trials)
    write_json(output / "conditions.json", {"prereg_commit": prereg_commit, "baseline": BASE, "trials": [
        {"seed": seed, "group": group, "run_id": run_id, "blind_id": blind_id}
        for seed, group, run_id, blind_id in trials
    ]})
    contexts = {"A": git(ROOT, "show", f"{BASE}:AGENTS.md"), "C": MINIMAL}
    blind = []
    for seed, group, run_id, blind_id in trials:
        result = run_sample(contexts[group], seed, output / run_id, output / f"{run_id}.transcript.json")
        blind.append({"id": blind_id, **result})
        print(f"完成 {len(blind)}/{len(trials)}", flush=True)
    random.shuffle(blind)
    write_json(output / "blind-packets.json", blind)


if __name__ == "__main__":
    main()
