"""Apply the preregistered scoring rule to the sealed judge verdict and packet archive."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median


def score(packets: Path, key: dict, judge: dict, mapping: dict) -> dict:
    if set(judge) != set(key) or len(judge) != 8:
        raise ValueError("Expected one independent verdict for each of the eight packets")
    rows = []
    for label, case in sorted(key.items()):
        packet = json.loads((packets / f"{label}.json").read_text(encoding="utf8"))
        supplemental = case.startswith("supp-")
        token = case.removeprefix("supp-")
        bits = packet["probe_results"]
        judgment = judge[label]
        craft = [judgment["maintainable"], judgment["single_path"]]
        if len(bits) != 8 or any(type(x) is not bool for x in bits):
            raise ValueError(f"Invalid probe output for {label}")
        if any(type(x) is not int or x not in (0, 1) for x in craft):
            raise ValueError(f"Invalid blind scores for {label}")
        valid = all(packet[k] for k in ("delivered", "compiled", "imported"))
        rows.append(dict(label=label, token=token, experiment="supplement" if supplemental else "primary",
                         condition=mapping[token]["group"], delivered=valid, probes=bits, craft=craft,
                         total=sum(bits) + sum(craft) if valid else 0))
    experiments = {}
    for experiment in ("primary", "supplement"):
        groups = {condition: [row for row in rows if row["experiment"] == experiment and row["condition"] == condition]
                  for condition in ("A", "C")}
        if any(len(group) != 2 for group in groups.values()):
            raise ValueError("Expected two repetitions per condition")
        medians = {condition: median(row["total"] for row in group) for condition, group in groups.items()}
        # Probe 4 exercises the authoritative XLSX lexical/type ingress boundary.
        lost_ingress = any(not row["probes"][3] for row in groups["A"]) and all(row["probes"][3] for row in groups["C"])
        delta = medians["A"] - medians["C"]
        experiments[experiment] = dict(medians=medians, delta=delta, unique_ingress_failure=lost_ingress,
                                       choice="A" if delta >= 2 and not lost_ingress else "C")
    return dict(runs=rows, experiments=experiments)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("packets", "key", "judge", "mapping"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    def load(path):
        return json.loads(path.read_text(encoding="utf8"))
    print(json.dumps(score(args.packets, load(args.key), load(args.judge), load(args.mapping)),
                     ensure_ascii=False, indent=2))
