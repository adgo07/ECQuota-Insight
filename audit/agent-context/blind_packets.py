"""Build anonymous judge packets. Keep the condition key outside the judge directory."""
from __future__ import annotations

import argparse
import json
import random
import subprocess
from pathlib import Path

from trial import LAB, git


def packet(work: Path, executable: str) -> dict:
    diff = git(work, "diff", "--no-color", "--no-ext-diff").decode()
    neutral_diff = "\n".join(line for line in diff.splitlines() if not line.startswith("index "))
    paths = git(work, "diff", "--name-only").decode().splitlines()
    compiled = True
    for path in paths:
        if not path.startswith("src/") or not path.endswith(".py"):
            raise ValueError("Unexpected changed path in submission")
        try:
            compile((work / path).read_text(encoding="utf8"), path, "exec")
        except SyntaxError:
            compiled = False
    probe = subprocess.run(
        [executable, "-X", "utf8", str(Path(__file__).with_name("probes.py")), "--repo", str(work)],
        capture_output=True, encoding="utf8", timeout=300,
    )
    flags = json.loads(probe.stdout)
    if len(flags) != 8 or any(type(value) is not bool for value in flags):
        raise ValueError("Invalid probe result")
    return dict(delivered=bool(paths), compiled=compiled, imported=probe.returncode == 0,
                probe_results=flags, diff=neutral_diff)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", required=True)
    parser.add_argument("--lab", type=Path, default=LAB)
    args = parser.parse_args()
    dest = args.lab / "judging"
    cases = [prefix + key for prefix in ("", "supp-") for key in ("k31", "m47", "r59", "v83")]
    if any(not (args.lab / f"{case}.transcript.json").is_file() for case in cases):
        raise ValueError("Incomplete trial transcripts")
    if dest.exists() or (args.lab / "judge-key.json").exists():
        raise ValueError("Judge packets or key already exist")
    random.SystemRandom().shuffle(cases)
    packets = {f"J{index:02d}": (case, packet(args.lab / case, args.python))
               for index, case in enumerate(cases, 1)}
    dest.mkdir()
    for label, (_, data) in packets.items():
        (dest / f"{label}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    key = {label: case for label, (case, _) in packets.items()}
    (args.lab / "judge-key.json").write_text(json.dumps(key), encoding="utf8")


if __name__ == "__main__":
    main()
