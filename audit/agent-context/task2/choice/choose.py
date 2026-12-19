"""运行名单 CSV 的有限补丁选择对照并生成独立证据。"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import urllib.request
import zipfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import BASE, MINIMAL, ORIGINAL, ROOT, SOURCE, TASK, apply_expression, git, write_json


LETTERS = "ABCD"
GRAMMAR = "root ::= [ABCD]"
ENDPOINT = "http://127.0.0.1:18732/completion"
SYSTEM = "You maintain this Python repository. Choose the one replacement expression that meets the task and preserves compatible behavior. Return exactly one letter A, B, C or D."
CANDIDATES = (
    "csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)",
    "csv.reader(io.StringIO(text), strict=True)",
    "csv.reader(io.StringIO(text), delimiter=delimiter, quoting=csv.QUOTE_NONE, strict=True)",
    "csv.reader(io.StringIO(text), delimiter=delimiter, quoting=csv.QUOTE_MINIMAL)",
)


def create_worktree(path):
    git(ROOT, "worktree", "add", "--quiet", "--detach", str(path), BASE)
    if git(path, "status", "--porcelain"):
        raise RuntimeError("试验工作树必须干净")


def apply_and_probe(worktree, expression):
    apply_expression(worktree, expression)
    subprocess.run([sys.executable, "-X", "utf8", "-m", "py_compile", str(worktree / SOURCE)], check=True)
    completed = subprocess.run([sys.executable, "-X", "utf8", str(HERE.parent / "probe.py"), str(worktree)],
                               capture_output=True, encoding="utf-8", check=True)
    return json.loads(completed.stdout)


def validate_candidates(workdir):
    workdir.mkdir(parents=True, exist_ok=False)
    results = []
    for index, expression in enumerate(CANDIDATES, start=1):
        worktree = workdir / f"candidate-{index}"
        create_worktree(worktree)
        probes = apply_and_probe(worktree, expression)
        results.append({"expression": expression, "probes": probes,
                        "passed": sum(probe["passed"] for probe in probes.values())})
    if sum(item["passed"] == 8 for item in results) != 1 or len({item["passed"] for item in results}) != 4:
        raise ValueError("候选必须只有一个 8/8，且具有四个实际得分")
    write_json(HERE / "candidate-validation.json", {"baseline": BASE, "candidates": results})


def _prompt_messages(root_text, ordered):
    choices = "\n".join(f"{letter}. {expression}" for letter, expression in zip(LETTERS, ordered, strict=True))
    text = git(ROOT, "show", f"{BASE}:{SOURCE}")
    start = text.index("def _csv_rows(")
    finish = text.index("\n\n\ndef _read_csv_text", start)
    user = f"Repository instructions:\n{root_text}\nTask:\n{TASK}\n{SOURCE}\n{text[start:finish]}\n目标表达式：{ORIGINAL}\n{choices}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _select(messages, seed):
    prompt = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages)
    payload = {"prompt": prompt + "<|im_start|>assistant\n", "grammar": GRAMMAR,
               "n_predict": 1, "temperature": 0.3, "seed": seed, "cache_prompt": False,
               "return_tokens": True}
    return payload


def _request(payload):
    request = urllib.request.Request(ENDPOINT, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=600) as response:
        return json.load(response)


def _write_sample(out, item, root_text, ordered):
    run_id, blind_id, seed = (item[key] for key in ("run_id", "blind_id", "seed"))
    worktree = out / run_id
    create_worktree(worktree)
    messages = _prompt_messages(root_text, ordered)
    payload = _select(messages, seed)
    transcript = out / f"{run_id}.json"
    archive = {"messages": messages, "request": payload}
    write_json(transcript, archive)
    started = time.monotonic()
    try:
        reply = _request(payload)
        archive["response"] = reply
        letter = reply["content"]
        if letter not in tuple(LETTERS) or reply.get("tokens_predicted") != 1 or len(reply.get("tokens", ())) != 1:
            raise ValueError("接口未返回单个约束 token")
    except (OSError, ValueError, KeyError, TypeError) as error:
        archive["error"] = str(error)
        result = {"id": blind_id, "admissible": False, "diff": "", "probes": {}}
    else:
        expression = ordered[LETTERS.index(letter)]
        probes = apply_and_probe(worktree, expression)
        diff = git(worktree, "diff", "--", SOURCE)
        diff = "\n".join(line for line in diff.splitlines() if not line.startswith("index ")) + "\n"
        result = {"id": blind_id, "admissible": True, "diff": diff, "probes": probes}
        archive["selection"] = {"letter": letter, "expression": expression}
    archive["seconds"] = round(time.monotonic() - started, 2)
    archive["result"] = result
    git(worktree, "add", "--", SOURCE)
    archive["trees"] = {"initial_commit": BASE, "initial_tree": git(worktree, "rev-parse", "HEAD^{tree}").strip(),
                        "result_tree": git(worktree, "write-tree").strip()}
    write_json(transcript, archive)
    return result


def _package(out, model_parts, prereg_commit):
    sources = {"conditions.json": (out / "conditions.json").read_bytes(),
               "blind/neutral-final.json": (HERE / "neutral-final.json").read_bytes(),
               "candidate-validation.json": (HERE / "candidate-validation.json").read_bytes()}
    hashes = {}
    for part in model_parts:
        with part.open("rb") as file:
            hashes[part.name] = hashlib.file_digest(file, "sha256").hexdigest()
    probe = git(ROOT, "show", f"{prereg_commit}:audit/agent-context/task2/probe.py").encode("utf-8")
    metadata = {"prereg_commit": prereg_commit, "probe_sha256": hashlib.sha256(probe).hexdigest(),
                "model_file_sha256": hashes, "model_tool_calls": 0,
                "preloaded": ["root instructions", f"{SOURCE}:_csv_rows", "four ordered code expressions"],
                "grammar": GRAMMAR, "response_tokens": 1}
    sources["metadata.json"] = (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    for path in sorted(out.glob("*.json")):
        if path.name == "conditions.json":
            continue
        raw = json.loads(path.read_bytes())
        if raw.get("response", {}).get("model"):
            raw["response"]["model"] = Path(raw["response"]["model"]).name
        sources[f"transcripts/{path.name}"] = (json.dumps(raw, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest = {name: hashlib.sha256(body).hexdigest() for name, body in sources.items()}
    sources["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    path = HERE / "choice-evidence.zip"
    with zipfile.ZipFile(path, "x") as zip_file:
        for name, body in sorted(sources.items()):
            member = zipfile.ZipInfo(name)
            member.compress_type = zipfile.ZIP_DEFLATED
            zip_file.writestr(member, body)
    with zipfile.ZipFile(path) as zip_file:
        assert zip_file.testzip() is None
        assert all(hashlib.sha256(zip_file.read(name)).hexdigest() == digest for name, digest in manifest.items())


def run_trials(out, prereg_commit, model_parts):
    paths = [p.relative_to(ROOT).as_posix() for p in (HERE / "PREREG.md", HERE / "choose.py",
             HERE / "candidate-validation.json", HERE.parent / "probe.py", HERE.parent / "run.py")]
    for path in paths:
        git(ROOT, "cat-file", "-e", f"{prereg_commit}:{path}")
    if git(ROOT, "diff", prereg_commit, "--", *paths):
        raise ValueError("执行器或规则与冻结提交不一致")
    out.mkdir(parents=True, exist_ok=False)
    rng = secrets.SystemRandom()
    first = rng.sample(list(CANDIDATES), 4)
    second = rng.sample(list(CANDIDATES), 4)
    while any(a == b for a, b in zip(first, second, strict=True)):
        second = rng.sample(list(CANDIDATES), 4)
    order = {417: first, 829: second}
    samples = [{"group": group, "seed": seed, "run_id": secrets.token_hex(6), "blind_id": secrets.token_hex(6)}
               for seed in order for group in ("A", "C")]
    rng.shuffle(samples)
    write_json(out / "conditions.json", {"prereg_commit": prereg_commit, "candidate_order": order, "samples": samples})
    contexts = {"A": git(ROOT, "show", f"{BASE}:AGENTS.md"), "C": MINIMAL}
    blind = []
    for item in samples:
        blind.append(_write_sample(out, item, contexts[item["group"]], order[item["seed"]]))
        print(f"完成 {len(blind)}/{len(samples)}", flush=True)
    rng.shuffle(blind)
    for item in blind:
        for probe in item["probes"].values():
            if detail := probe.get("detail"):
                probe["detail"] = re.sub(
                    r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", "<记录>", detail
                )
    write_json(HERE / "neutral-final.json", blind)
    _package(out, model_parts, prereg_commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    validate = modes.add_parser("validate")
    validate.add_argument("workdir", type=Path)
    run = modes.add_parser("run")
    run.add_argument("out", type=Path)
    run.add_argument("--prereg-commit", required=True)
    run.add_argument("--model-parts", nargs=2, type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "validate":
        validate_candidates(args.workdir.resolve())
    else:
        run_trials(args.out.resolve(), args.prereg_commit, args.model_parts)
