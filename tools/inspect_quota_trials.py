"""从现行候选规则和逐项手算用例生成离线核算能力清单，并重放阈值判定。"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from uebench.application.industry_benchmark import (
    STANDARDS, adapter_for, context_fields, evaluate_metric, load_rules, product_groups,
)
from uebench.domain.models import Grade, StandardDefinition
from uebench.domain.nx15.construction_products import share_groups
from uebench.domain.trial_basic_inputs import basic_recipe, verified_input


def inspect_standard(standard_id):
    filename = f"{standard_id}.json"
    path = ROOT / "data/definitions" / filename
    if not path.is_file():
        path = ROOT / "src/uebench/resources/edition_catalogue" / filename
    definition = StandardDefinition.model_validate_json(path.read_bytes())
    spec, revision = load_rules(definition)
    adapter = adapter_for(standard_id)
    mapping = "GB" + standard_id.removeprefix("gb-")
    cases_path = ROOT / "standards/mappings" / mapping / "cases.json"
    cases = json.loads(cases_path.read_bytes())
    by_row = defaultdict(list)
    for case in cases:
        by_row[case["row"]].append(case)

    metrics = []
    for row in spec["rows"]:
        key = row["key"]
        vectors = by_row.pop(key, [])
        for case in vectors:
            conditions = case.get("conditions", {})
            table_only = bool(context_fields(adapter, standard_id, key)) and not conditions
            case["verification"] = "table" if table_only else "indicator"
            _, _, grade = evaluate_metric(
                row, case["value"], case.get("count", row.get("count_base")),
                standard_id=None if table_only else standard_id, conditions=conditions, adapter=adapter,
            )
            expected = case["expected"]
            if expected == "达到":
                passed = row.get("criterion") and grade in (Grade.LEVEL_1, Grade.LEVEL_2, Grade.LEVEL_3)
            elif expected == "超过限额":
                passed = grade == Grade.NOT_QUALIFIED
            else:
                passed = grade == Grade(f"LEVEL_{expected}")
            if not passed:
                raise ValueError(f"{standard_id}/{key} {case!r} 实际等级 {grade.value}")
        detail = dict(adapter.fields(standard_id, key))
        context = dict(context_fields(adapter, standard_id, key))
        recipes = {}
        verified_fields = {}
        for kind, fields in (("detail", detail), ("context", context)):
            for name, caption in fields.items():
                verified = verified_input(standard_id, key, kind, name)
                if verified is not None:
                    unit, reason = verified
                    verified_fields.setdefault(kind, {})[name] = {
                        "data_type": "decimal", "unit": unit, "reason": reason,
                    }
                recipe = basic_recipe(standard_id, key, kind, name, caption)
                if recipe is not None:
                    recipes.setdefault(kind, {})[name] = {
                        "operation": recipe.operation, "unit": recipe.output_unit,
                        "inputs": [column.caption for column in recipe.inputs],
                        "columns": [
                            {"label": column.label, "data_type": "choice" if column.choices else "decimal",
                             "unit": column.unit, "minimum": column.minimum,
                             "maximum": column.maximum, "allow_zero": column.allow_zero,
                             "scale": column.scale, "choices": column.choices, "reference": column.reference,
                             "allow_manual_fallback": column.allow_manual_fallback, "default": column.default}
                            for column in recipe.inputs
                        ],
                        "formula": recipe.formula, "instructions": recipe.instructions,
                    }
        metrics.append({
            "key": key, "label": row["label"], "metric": row["metric"], "unit": row["unit"],
            "basis": row["basis"], "reference": row["reference"],
            "detail_inputs": detail, "condition_inputs": context, "basic_inputs": recipes,
            "verified_only_inputs": verified_fields,
            "share_groups": share_groups(standard_id, key),
            "cases": vectors,
        })
    if by_row:
        raise ValueError(f"{standard_id} 存在找不到指标的用例：{list(by_row)}")
    return {
        "standard_id": standard_id, "number": definition.number, "title": spec["title"],
        "source_sha256": definition.source_sha256, "rule_revision": revision,
        "case_source": cases_path.relative_to(ROOT).as_posix(),
        "group_count": len(product_groups(spec)), "case_count": len(cases), "metrics": metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standard", choices=sorted(STANDARDS), help="只重放指定标准版本")
    parser.add_argument("--json", action="store_true", help="输出各指标录入项、依据及跨端重放用例")
    args = parser.parse_args()
    ids = [args.standard] if args.standard else sorted(STANDARDS)
    results = [inspect_standard(sid) for sid in ids]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
        return
    print("| 标准与逐项映射 | 工况 | 指标 | 含明细录入的指标 | 有逐项 JSON 用例的指标 | 边界用例 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for item in results:
        metrics = item["metrics"]
        link = "../../" + item["case_source"].replace("/cases.json", "/README.md")
        print(f"| [{item['number']} {item['title']}]({link}) | {item['group_count']} | "
              f"{len(metrics)} | {sum(bool(m['detail_inputs']) for m in metrics)} | {sum(bool(m['cases']) for m in metrics)} | {item['case_count']} |")


if __name__ == "__main__":
    main()
