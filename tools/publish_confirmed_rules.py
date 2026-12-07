from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from openpyxl import load_workbook

from uebench.domain.models import PublicationStatus, StandardDefinition


def validate_confirmation(
    path: Path,
    reviewed_ids: set[str],
    published_ids: set[str],
    all_ids: set[str],
    *,
    scope_count: int,
) -> set[str]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    if "规则确认" not in workbook.sheetnames:
        raise ValueError("确认文件缺少“规则确认”工作表")
    sheet = workbook["规则确认"]
    headers = {cell.value: index for index, cell in enumerate(next(sheet.iter_rows(min_row=3, max_row=3)))}
    required = {"指标ID", "确认结论", "确认人", "确认日期"}
    missing = required - set(headers)
    if missing:
        raise ValueError(f"确认文件缺少列：{', '.join(sorted(missing))}")
    confirmed: set[str] = set()
    seen: set[str] = set()
    errors: list[str] = []
    for row_number, row in enumerate(sheet.iter_rows(min_row=4), start=4):
        indicator_id = row[headers["指标ID"]].value
        if not indicator_id:
            continue
        indicator_key = str(indicator_id)
        if indicator_key in seen:
            errors.append(f"指标ID重复：{indicator_id}")
        seen.add(indicator_key)
        conclusion = row[headers["确认结论"]].value
        reviewer = row[headers["确认人"]].value
        confirmed_at = row[headers["确认日期"]].value
        if indicator_key not in all_ids:
            errors.append(f"第{row_number}行 {indicator_id} 不属于当前{scope_count}项规则")
            continue
        # A published row may remain in a historical confirmation workbook.
        # It is immutable and does not need to be re-confirmed on later runs.
        if indicator_key in published_ids:
            continue
        if indicator_key in reviewed_ids:
            if conclusion != "同意发布":
                errors.append(f"第{row_number}行 {indicator_id} 尚未同意发布")
            if not reviewer:
                errors.append(f"第{row_number}行 {indicator_id} 缺少确认人")
            if not confirmed_at:
                errors.append(f"第{row_number}行 {indicator_id} 缺少确认日期")
        elif conclusion == "同意发布":
            errors.append(f"第{row_number}行 {indicator_id} 当前仍为draft，完成原文复核和规则录入后才能确认发布")
        if indicator_key in reviewed_ids and conclusion == "同意发布":
            confirmed.add(indicator_key)
    if errors:
        raise ValueError("\n".join(errors))
    return confirmed


def main() -> None:
    parser = argparse.ArgumentParser(description="只读核验历史规则确认表")
    parser.add_argument("confirmation", type=Path)
    parser.add_argument("source_dir", type=Path, nargs="?", help=argparse.SUPPRESS)
    parser.add_argument("--data-dir", type=Path, help="包含历史确认表配套范围和定义的工作区")
    parser.add_argument("--scope", type=Path, help="范围清单；省略时优先使用data-dir/scope-63.json或scope-44.json")
    # Accept the old options so saved read-only commands still work.
    parser.add_argument("--private-key", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--data-version", help=argparse.SUPPRESS)
    parser.add_argument("--apply", action="store_true", help="兼容旧命令，指定后拒绝写入")
    args = parser.parse_args()
    # Current governance: TASK_STATE.md:131 and HANDOFF.md:49 retain only the
    # read-only confirmation check. The former multi-definition writer is retired.
    if args.apply:
        raise SystemExit("旧确认表 --apply 写入通道已退役；请从批准映射与显式交付范围建立新标准包。")

    if args.data_dir is None:
        parser.error("请通过 --data-dir 指定历史确认表使用的工作区。")
    data_dir = args.data_dir.resolve()
    if args.scope:
        scope_path = args.scope.resolve()
    else:
        scope_candidates = [data_dir / "scope-63.json", data_dir / "scope-44.json"]
        scope_path = next((candidate for candidate in scope_candidates if candidate.exists()), None)
    if scope_path is None or not scope_path.exists():
        raise ValueError(f"数据目录缺少范围清单：{data_dir}")
    listed_numbers = json.loads(scope_path.read_text(encoding="utf-8")).get("standards", [])
    scope_numbers = set(listed_numbers)
    if not scope_numbers:
        raise ValueError(f"范围清单没有标准编号：{scope_path}")
    if len(listed_numbers) != len(scope_numbers):
        raise ValueError(f"范围清单存在重复标准编号：{scope_path}")
    definitions = []
    for path in sorted((data_dir / "definitions").glob("*.json")):
        definition = StandardDefinition.model_validate_json(path.read_text(encoding="utf-8"))
        if definition.number in scope_numbers:
            definitions.append(definition)
    if not definitions:
        raise ValueError(f"范围内没有规则定义：{scope_path}")
    definition_numbers = {definition.number for definition in definitions}
    missing_numbers = sorted(scope_numbers - definition_numbers)
    if missing_numbers:
        raise ValueError(f"范围内缺少规则定义：{missing_numbers}")
    if len(definition_numbers) != len(definitions):
        raise ValueError(f"范围内的规则定义存在重复标准编号：{data_dir}")
    scope_count = len(scope_numbers)
    reviewed_ids = {
        indicator.id
        for definition in definitions
        if definition.publication_status is PublicationStatus.REVIEWED
        for product in definition.products
        for indicator in product.indicators
    }
    published_ids = {
        indicator.id
        for definition in definitions
        if definition.publication_status is PublicationStatus.PUBLISHED
        for product in definition.products
        for indicator in product.indicators
    }
    all_ids = {
        indicator.id
        for definition in definitions
        for product in definition.products
        for indicator in product.indicators
    }
    try:
        confirmed = validate_confirmation(args.confirmation.resolve(), reviewed_ids, published_ids, all_ids, scope_count=scope_count)
    except (OSError, ValueError) as exc:
        lines = str(exc).splitlines()
        preview = lines[:20]
        if len(lines) > len(preview):
            preview.append(f"……其余{len(lines) - len(preview)}条错误已省略")
        print("确认表校验失败：\n" + "\n".join(preview), file=sys.stderr)
        raise SystemExit(2) from exc
    if confirmed != reviewed_ids:
        missing = sorted(reviewed_ids - confirmed)
        extra = sorted(confirmed - reviewed_ids)
        raise ValueError(f"确认指标集合不一致；缺少={missing}；多出={extra}")
    print(f"确认表验证通过：{len(confirmed)}个指标。")
    print("未指定 --apply，未修改规则状态、未生成published标准包。")


if __name__ == "__main__":
    main()
