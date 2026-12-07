"""Verify and package the eight completed context trials from the local lab."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from trial import BASE, LAB, MINIMAL, ROOT, git


AUDIT = Path(__file__).resolve().parent
TOKENS = ("k31", "r59", "m47", "v83")
CASES = TOKENS + tuple(f"supp-{token}" for token in TOKENS)
SOURCE = "src/uebench/application/batch_inputs.py"
PROSE_SUFFIXES = (".md", ".mdc", ".rst", ".html")
ROUTES = ("active_reads", "root_injections", "common_source_injections", "find_hits", "list_hits")
EVIDENCE_DOCUMENTS = {
    "preregistration.md": "57415ce443f310826114fd5a77e6f0540dd776d4",
    "amendment.md": "eba1c4cc0fc2d72ecc7e47385f2008fbb3beeed7",
    "supplement-prereg.md": "6ec30be3bf85424701a34bfd2d3030c0f4a64610",
    "probes.py": "eba1c4cc0fc2d72ecc7e47385f2008fbb3beeed7",
}
SECRET_MARKERS = (
    re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{25,}|sk-(?:proj-)?[A-Za-z0-9_-]{24,})\b"),
    re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(rb"https?://[^\s/:]+:[^\s/@]+@"),
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def as_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def json_file(path: Path):
    return json.loads(path.read_bytes())


def public_transcript(transcript: dict) -> bytes:
    # The model name returned by the local server can be an absolute host path.
    # Preserve every visible message and remove only the server-side path prefix.
    metadata = [transcript, *transcript.get("timings", ())]
    for entry in metadata:
        model = entry.get("model")
        if isinstance(model, str) and re.match(r"^(?:[A-Za-z]:[/\\]|[/\\])", model):
            entry["model"] = re.split(r"[/\\]", model)[-1]
    return as_json(transcript)


def git_text(path: Path, *args: str) -> str:
    return git(path, *args).decode("utf-8").replace("\r\n", "\n")


def tree_entries(commit: str) -> dict[str, tuple[str, str, str]]:
    entries = {}
    for line in git(ROOT, "ls-tree", "-r", "-z", commit).decode("utf-8").split("\0"):
        if line:
            meta, path = line.split("\t", 1)
            mode, kind, oid = meta.split()
            entries[path] = mode, kind, oid
    return entries


def tsv(columns: list[str], rows) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def collect_baseline() -> tuple[list[dict[str, str]], dict[str, tuple[str, str, str]]]:
    with (AUDIT / "inventory.tsv").open(newline="", encoding="utf-8") as stream:
        inventory = list(csv.DictReader(stream, delimiter="\t"))
    actual = tree_entries(BASE)
    listed = {row["path"]: (row["git_mode"], row["git_type"], row["blob_oid"]) for row in inventory}
    require(len(inventory) == len(listed) == 1172 and listed == actual, "baseline inventory differs from Git")
    return inventory, actual


def check_condition(group: str, commit: str, base_tree: dict, snapshot: dict) -> None:
    if group == "A":
        require(commit == BASE and snapshot == base_tree, "A must use the unchanged baseline")
        return
    require(group == "C", "unknown experimental condition")
    shared = {
        path: value for path, value in base_tree.items()
        if path != "AGENTS.md" and not path.lower().endswith(PROSE_SUFFIXES)
    }
    require({path: value for path, value in snapshot.items() if path != "AGENTS.md"} == shared,
            "C may remove prose only")
    require(git_text(ROOT, "show", f"{commit}:AGENTS.md") == MINIMAL, "C root prompt differs from preregistration")


def record(ledger: dict, path: str, route: str, case: str, count: int = 1) -> None:
    ledger[path][route][case] += count


def next_action_turn(case: str, action: dict, turns: list[dict], replies: list[dict], start: int) -> int:
    expected_reply = "Interface reply:\n" + action["output"]
    for i in range(start, len(replies)):
        if replies[i]["content"] != expected_reply:
            continue
        try:
            request = json.loads(turns[i]["content"])
        except json.JSONDecodeError:
            continue
        if request == action["request"]:
            return i + 1
    raise ValueError(f"{case} action log not present in the transcript")


def interactive_access(
    case: str, transcript: dict, actions: list[dict], root: str, ledger: dict, snapshot: dict, commit: str
) -> dict:
    messages = transcript["messages"]
    require([item["role"] for item in messages[:2]] == ["system", "user"], f"{case} missing prompt messages")
    require(messages[1]["content"].startswith("Repository instructions:\n" + root + "\nTask:\n"),
            f"{case} injected root differs from the input Git tree")
    require(actions[0]["op"] == "start" and actions[0]["ok"] and actions[0]["output"] == root,
            f"{case} start reply differs from the input Git tree")
    record(ledger, "AGENTS.md", "root_injections", case)
    assistant_turns = messages[2::2]
    interface_replies = messages[3::2]
    require(len(assistant_turns) == len(interface_replies), f"{case} incomplete message pair")
    require(all(turn["role"] == "assistant" for turn in assistant_turns), f"{case} invalid role sequence")
    require(all(turn["role"] == "user" for turn in interface_replies), f"{case} invalid reply sequence")
    position = 0
    counts = Counter()
    opened_lines = defaultdict(set)
    for action in actions:
        op, output = action["op"], action["output"]
        require(digest(output.encode("utf-8")) == action["sha256"], f"{case} alters a recorded reply")
        if op == "start":
            continue
        position = next_action_turn(case, action, assistant_turns, interface_replies, position)
        counts[f"{op}_requests"] += 1
        if not action["ok"]:
            counts[f"{op}_failures"] += 1
            continue
        if op == "read" and output:
            path = action["request"]["path"]
            require(path in snapshot, f"{case} read outside its input Git tree")
            source_lines = git_text(ROOT, "show", f"{commit}:{path}").removeprefix("\ufeff").splitlines()
            start = max(1, int(action["request"].get("line", 1)))
            end = start - 1 + min(160, int(action["request"].get("lines", 120)))
            require(output == "\n".join(source_lines[start - 1:end]), f"{case} read differs from the input Git tree")
            record(ledger, path, "active_reads", case)
            counts["read_lines_delivered"] += len(output.splitlines())
            opened_lines[path].update(range(start, start + len(output.splitlines())))
        if op in {"find", "list"}:
            route = "find_hits" if op == "find" else "list_hits"
            for match in output.splitlines():
                if op == "find":
                    path, sep, line_number = match.rpartition(":")
                    require(bool(sep) and line_number.isdecimal(), f"{case} malformed find result")
                else:
                    path = match
                require(path in snapshot, f"{case} search returned a path outside its input Git tree")
                record(ledger, path, route, case)
                counts[route] += 1
    if opened_lines:
        counts["read_unique_source_lines"] = sum(map(len, opened_lines.values()))
    return dict(counts)


def supplemental_access(case: str, transcript: dict, root: str, source: str, ledger: dict) -> dict:
    messages = transcript["messages"]
    require([item["role"] for item in messages] == ["system", "user", "assistant"],
            f"{case} supplemental transcript must have one completion")
    prompt = messages[1]["content"]
    require(prompt.startswith("Repository instructions:\n" + root + "\nTask:\n")
            and prompt.endswith("\n" + SOURCE + "\n" + source), f"{case} supplemental injection changed")
    record(ledger, "AGENTS.md", "root_injections", case)
    record(ledger, SOURCE, "common_source_injections", case)
    return {"common_source_lines_delivered": len(source.splitlines())}


def compare_packet(work: Path, packet: dict) -> list[str]:
    require(set(packet) == {"delivered", "compiled", "imported", "probe_results", "diff"}, "packet has non-neutral fields")
    require(all(type(packet[name]) is bool for name in ("delivered", "compiled", "imported")), "invalid packet status")
    flags = packet["probe_results"]
    require(len(flags) == 8 and all(type(value) is bool for value in flags), "invalid packet probes")
    diff = git_text(work, "diff", "--no-color", "--no-ext-diff")
    normalized_diff = "\n".join(line for line in diff.splitlines() if not line.startswith("index "))
    require(packet["diff"] == normalized_diff, "packet no longer matches the trial worktree")
    require(not git(work, "diff", "--cached", "--name-only"), "unexpected staged experiment edits")
    require(not git(work, "ls-files", "--others", "--exclude-standard", "-z"), "unexpected untracked trial files")
    changed = [path.decode("utf-8") for path in git(work, "diff", "--name-only", "-z").split(b"\0") if path]
    require(packet["delivered"] == bool(changed), "packet delivery flag differs from Git")
    require(all(path.startswith("src/") and path.endswith(".py") for path in changed), "experiment edited outside source")
    return changed


def access_report(inventory: list[dict], ledger: dict, snapshots: dict[str, dict]) -> tuple[bytes, dict]:
    rows = []
    columns = ["path", "baseline_blob_oid", "role", "scan_mode", "text_lines", "available_in_A", "available_in_C", *ROUTES]
    for item in inventory:
        path = item["path"]
        rows.append([
            path, item["blob_oid"], item["role"], item["scan_mode"], item["text_lines"],
            int(path in snapshots["A"]), int(path in snapshots["C"]),
            *(",".join(f"{case}={count}" for case, count in sorted(ledger[path][route].items())) or "-" for route in ROUTES),
        ])
    summary = {
        "baseline_paths": len(inventory),
        "decoded_text_paths": sum(bool(item["encoding"]) for item in inventory),
        "decoded_text_lines": sum(int(item["text_lines"] or 0) for item in inventory),
        "scan_modes": dict(Counter(item["scan_mode"] for item in inventory)),
        "route_path_counts": {route: sum(bool(routes[route]) for routes in ledger.values()) for route in ROUTES},
        "route_total_records": {route: sum(sum(routes[route].values()) for routes in ledger.values()) for route in ROUTES},
        "content_exposed_paths": sum(any(routes[route] for route in ROUTES[:3]) for routes in ledger.values()),
        "available_paths": {group: len(snapshot) for group, snapshot in sorted(snapshots.items())},
        "available_decoded_text_paths": {
            group: sum(bool(item["encoding"]) and item["path"] in snapshot for item in inventory)
            for group, snapshot in sorted(snapshots.items())
        },
    }
    return tsv(columns, rows), summary


def collect(lab: Path) -> tuple[dict[str, bytes], bytes, dict]:
    inventory, base_tree = collect_baseline()
    mapping = json_file(lab / "mapping.json")
    key = json_file(lab / "judge-key.json")
    require(set(mapping) == set(TOKENS), "missing trial assignment")
    require(Counter(item["group"] for item in mapping.values()) == {"A": 2, "C": 2}, "unbalanced trial assignment")
    require(set(key) == {f"J{i:02}" for i in range(1, 9)} and set(key.values()) == set(CASES),
            "expected eight different blinded judge packets")
    identifiers = {case: identifier for identifier, case in key.items()}
    bundle = {"assignments/mapping.json": as_json(mapping), "assignments/judge-key.json": as_json(key)}
    ledger = defaultdict(lambda: defaultdict(Counter))
    snapshots = {}
    trees = {}
    trials = {}
    source = git_text(ROOT, "show", f"{BASE}:{SOURCE}")
    for case in CASES:
        token = case.removeprefix("supp-")
        commit, group = mapping[token]["commit"], mapping[token]["group"]
        work = lab / case
        require(git_text(work, "rev-parse", "HEAD").strip() == commit, f"{case} is not at its assigned input commit")
        if commit not in trees:
            snapshot = tree_entries(commit)
            check_condition(group, commit, base_tree, snapshot)
            trees[commit] = snapshot
            snapshots[group] = snapshot
            bundle[f"trees/{commit}.tsv"] = tsv(
                ["path", "mode", "type", "object_id"], ([path, *meta] for path, meta in sorted(snapshot.items()))
            )
        root = git_text(ROOT, "show", f"{commit}:AGENTS.md")
        filename = f"{case}.transcript.json"
        raw_transcript = (lab / filename).read_bytes()
        transcript = json.loads(raw_transcript)
        bundle[f"transcripts/{filename}"] = public_transcript(transcript)
        if case.startswith("supp-"):
            counts = supplemental_access(case, transcript, root, source, ledger)
            require(type(transcript["accepted"]) is bool, f"{case} missing final acceptance status")
            allowed_changes = {SOURCE} if transcript["accepted"] else set()
        else:
            action_file = f"{case}.jsonl"
            raw_actions = (lab / action_file).read_bytes()
            actions = [json.loads(line) for line in raw_actions.splitlines()]
            bundle[f"transcripts/{action_file}"] = raw_actions
            counts = interactive_access(case, transcript, actions, root, ledger, trees[commit], commit)
            allowed_changes = {
                edit["path"] for action in actions if action["op"] == "submit" and action["ok"]
                for edit in action["request"]["edits"]
            }
        packet_file = f"{identifiers[case]}.json"
        packet_data = (lab / "judging" / packet_file).read_bytes()
        bundle[f"packets/{packet_file}"] = packet_data
        changed = compare_packet(work, json.loads(packet_data))
        require(set(changed) <= allowed_changes, f"{case} has edits not accepted by its protocol")
        trial = {
            "condition": group,
            "judge_packet": identifiers[case],
            "pristine_input_commit": commit,
            "pristine_input_tree": git_text(ROOT, "rev-parse", f"{commit}^{{tree}}").strip(),
            "post_run_changed_paths": changed,
            "root_injected_lines": len(root.splitlines()),
            "original_transcript_sha256": digest(raw_transcript),
            "visible_messages_sha256": digest(as_json(transcript["messages"])),
            "access_counts": counts,
        }
        trials[case] = trial
    access, summary = access_report(inventory, ledger, snapshots)
    registrations = {}
    for name, commit in EVIDENCE_DOCUMENTS.items():
        path = (AUDIT / name).relative_to(ROOT).as_posix()
        ref = f"{commit}:{path}"
        data = git(ROOT, "show", ref)
        bundle[f"preregistration/{name}"] = data
        registrations[name] = {"commit": commit, "blob_oid": git_text(ROOT, "rev-parse", ref).strip()}
    probe_hash = digest(bundle["preregistration/probes.py"])
    require(probe_hash.encode() in bundle["preregistration/amendment.md"],
            "probe file bytes differ from the preregistered digest")
    require((AUDIT / "probes.py").read_bytes().replace(b"\r\n", b"\n") == bundle["preregistration/probes.py"],
            "executed probe source must match the frozen Git blob")
    bundle["file-access.tsv"] = access
    manifest = {
        "baseline_commit": BASE,
        "preregistered_probe_sha256": probe_hash,
        "preregistration_git_blobs": registrations,
        "summary": summary,
        "trials": trials,
        "members_sha256": {name: digest(data) for name, data in sorted(bundle.items())},
    }
    bundle["manifest.json"] = as_json(manifest)
    for name, data in bundle.items():
        require(not any(marker.search(data) for marker in SECRET_MARKERS), f"potential credential in {name}")
    return bundle, access, manifest


def write_package(output: Path, bundle: dict[str, bytes], access: bytes, manifest: dict) -> None:
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "experiment-evidence.zip"
    temporary = output / "experiment-evidence.zip.tmp"
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zipped:
        for name, data in sorted(bundle.items()):
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            zipped.writestr(info, data, compresslevel=9)
    with zipfile.ZipFile(temporary) as zipped:
        require(zipped.testzip() is None, "evidence package CRC failure")
        for name, expected in manifest["members_sha256"].items():
            require(digest(zipped.read(name)) == expected, "packaged member changed")
    temporary.replace(archive)
    (output / "file-access.tsv").write_bytes(access)
    (output / "experiment-evidence-manifest.json").write_bytes(as_json({
        **manifest, "archive_sha256": digest(archive.read_bytes()),
    }))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, default=LAB)
    parser.add_argument("--output", type=Path, default=AUDIT)
    args = parser.parse_args()
    bundle, access, manifest = collect(args.lab)
    write_package(args.output, bundle, access, manifest)
    print(as_json(manifest["summary"]).decode("utf-8"), end="")


if __name__ == "__main__":
    main()
