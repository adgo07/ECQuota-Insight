"""运行预注册的 8 项企业名单导入探针。

用法：python probes.py --repo /path/to/variant
标准输出是按预注册顺序排列的 8 位 JSON 布尔数组。
应用无法导入时输出全 false 并以状态 2 退出；探针判定失败仍输出完整数组。
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from openpyxl import Workbook


COAL = "GB 29446-2019"
CEMENT = "GB 16780-2021"
COKE = "GB 21342-2025"
STANDARD_IDS = {
    COAL: "gb-29446-2019",
    CEMENT: "gb-16780-2021",
    COKE: "gb-21342-2025",
}
ELECTRICITY = "统计期内选煤电力消耗量（kW·h）"
RAW_COAL = "统计期内入选原煤量（t）"
CLINKER = "水泥第1条生产线熟料自产总产量（t）"
CLINKER_CONSUMPTION = "水泥第1条生产线生产水泥消耗的熟料总量（t）"
PROCESS_ENERGY = "加工耗能（kgce）"
DRY_COKE = "干全焦产量（t）"
SHEET_NAME = "企业名单"
CSV_NAME = "roster.csv"


@dataclass(frozen=True)
class Observation:
    form_inputs: list[dict[str, str]]
    accepted: list[str]
    skipped: list[str]


class RosterProbes:
    def __init__(self, repo: Path) -> None:
        source = (repo / "src").resolve(strict=True)
        if not (source / "uebench" / "__init__.py").is_file():
            raise FileNotFoundError("指定仓库缺少 src/uebench 软件包")
        sys.path.insert(0, str(source))

        import uebench
        from uebench.bootstrap import create_context
        from uebench.domain.models import StandardDefinition
        from uebench.infrastructure.logging import close_logging

        if not Path(uebench.__file__).resolve().is_relative_to(source):
            raise ImportError("未从指定仓库载入 uebench")
        definitions = repo / "data" / "definitions"
        self.standards = [
            StandardDefinition.model_validate_json((definitions / f"{identifier}.json").read_bytes())
            for identifier in STANDARD_IDS.values()
        ]
        self.create_context = create_context
        self.close_logging = close_logging

    def observe(self, columns, rows, *, source_type="csv") -> Observation:
        header = ("企业名称", "标准编号", *columns)
        names = [f"探针企业{number:02d}" for number in range(1, len(rows) + 1)]
        table = [header, *((name, *row) for name, row in zip(names, rows, strict=True))]
        with TemporaryDirectory(prefix="ecquota-roster-probe-") as directory:
            root = Path(directory)
            try:
                context = self.create_context(root / "data")
                try:
                    store = context.create_batch_roster()
                    if source_type == "paste":
                        text = io.StringIO(newline="")
                        csv.writer(text, delimiter="\t").writerows(table)
                        feedback = store.import_text(text.getvalue(), self.standards)
                    else:
                        source = root / (CSV_NAME if source_type == "csv" else "roster.xlsx")
                        if source_type == "csv":
                            with source.open("w", encoding="utf-8-sig", newline="") as stream:
                                csv.writer(stream).writerows(table)
                        elif source_type == "xlsx":
                            workbook = Workbook()
                            try:
                                sheet = workbook.active
                                sheet.title = SHEET_NAME
                                for row in table:
                                    sheet.append(row)
                                workbook.save(source)
                            finally:
                                workbook.close()
                        else:
                            raise ValueError(f"未知探针来源 {source_type!r}")
                        feedback = store.import_file(source, self.standards)

                    persisted = store.rows
                    if feedback.added != len(rows) or feedback.invalid or feedback.duplicates:
                        raise ValueError("数值导入改变了名单行的处理结果")
                    if [row.organization for row in persisted] != names:
                        raise ValueError("数值导入改变了企业名单")
                    if [row.standard_id for row in persisted] != [STANDARD_IDS.get(row[0], "") for row in rows]:
                        raise ValueError("数值导入改变了行对应的标准")
                    return Observation(
                        [row.form_inputs for row in persisted],
                        feedback.accepted_inputs,
                        feedback.skipped_inputs,
                    )
                finally:
                    context.database.dispose()
            finally:
                self.close_logging()

    def multiple_groups(self) -> bool:
        result = self.observe((ELECTRICITY,), [(COAL, "1,234,567.50")])
        fields = result.form_inputs[0]
        return fields.keys() == {ELECTRICITY} and Decimal(fields[ELECTRICITY]) == Decimal("1234567.50")

    def invalid_groups(self) -> bool:
        malformed = (
            ",123", "123,", "1,,234", "1,23", "1,2345", "1234,567", "1,23,456",
            "1,234,56", "1.234,567", "1,234.5,67", "1, 234", "1，234",
        )
        rows = [(COAL, value) for value in malformed]
        result = self.observe((ELECTRICITY,), rows)
        return not any(result.form_inputs)

    def lexical_precision(self) -> bool:
        grouped = "12,345,678,901,234,567,890.1234567890123456789000"
        plain = "1.234567890123456789012345678901234000"
        result = self.observe((ELECTRICITY,), [(COAL, grouped), (COAL, plain)])
        return result.form_inputs == [
            {ELECTRICITY: "12345678901234567890.1234567890123456789000"},
            {ELECTRICITY: plain},
        ]

    def xlsx_text_only(self) -> bool:
        rows = [(COAL, value) for value in (1234, 1234.50, True, "=1234.50", "#DIV/0!")]
        result = self.observe((ELECTRICITY,), rows, source_type="xlsx")
        return not any(result.form_inputs)

    def paste_still_rejected(self) -> bool:
        result = self.observe(
            (ELECTRICITY, RAW_COAL),
            [(COAL, "1,234.50", "1200")],
            source_type="paste",
        )
        return result.form_inputs == [{}] and not result.accepted and len(result.skipped) == 2

    def existing_numeric_rules(self) -> bool:
        columns = (ELECTRICITY, RAW_COAL, CLINKER, CLINKER_CONSUMPTION, PROCESS_ENERGY, DRY_COKE)
        rows = [
            (COAL, "0", "-120", None, None, None, None),
            (COAL, "+120.00", "42", None, None, None, None),
            (CEMENT, "125", None, "0", "0", None, None),
            (CEMENT, None, None, "-2", "-1", None, None),
            (CEMENT, None, None, "2", "1", None, None),
            (COKE, None, None, None, None, "-2.50", "0"),
            (COKE, None, None, None, None, "0", "-1"),
            (COKE, None, None, None, None, "2", "1"),
            ("无匹配标准", "160", "12", None, None, None, None),
        ]
        result = self.observe(columns, rows)
        return result.form_inputs == [
            {},
            {ELECTRICITY: "+120.00", RAW_COAL: "42"},
            {CLINKER_CONSUMPTION: "0"},
            {},
            {CLINKER: "2", CLINKER_CONSUMPTION: "1"},
            {PROCESS_ENERGY: "-2.50"},
            {PROCESS_ENERGY: "0"},
            {PROCESS_ENERGY: "2", DRY_COKE: "1"},
            {},
        ]

    def ungrouped_decimals_and_exponents(self) -> bool:
        originals = ("12", "+120.00", ".50", "125.", "1e3", "6.02E+23", "9e-07", "  1200.50  ")
        result = self.observe((ELECTRICITY,), [(COAL, value) for value in originals])
        return result.form_inputs == [{ELECTRICITY: value.strip()} for value in originals]

    def csv_and_xlsx_with_feedback(self) -> bool:
        rows = [(COAL, "1,234.50", "5,678"), (COAL, "12,34.56", "125.00")]
        expected = [{ELECTRICITY: "1234.50", RAW_COAL: "5678"}, {RAW_COAL: "125.00"}]
        verdicts = []
        for source_type, label in (("csv", CSV_NAME), ("xlsx", SHEET_NAME)):
            result = self.observe((ELECTRICITY, RAW_COAL), rows, source_type=source_type)
            accepted = [
                f"{label} 第 2 行 {ELECTRICITY}",
                f"{label} 第 2 行 {RAW_COAL}",
                f"{label} 第 3 行 {RAW_COAL}",
            ]
            skipped_prefix = f"{label} 第 3 行 {ELECTRICITY}（"
            verdicts.append(
                result.form_inputs == expected
                and sorted(result.accepted) == sorted(accepted)
                and len(result.skipped) == 1
                and result.skipped[0].startswith(skipped_prefix)
                and result.skipped[0].endswith("）")
                and len(result.skipped[0]) > len(skipped_prefix) + 1
            )
        return all(verdicts)


PROBES = (
    RosterProbes.multiple_groups,
    RosterProbes.invalid_groups,
    RosterProbes.lexical_precision,
    RosterProbes.xlsx_text_only,
    RosterProbes.paste_still_rejected,
    RosterProbes.existing_numeric_rules,
    RosterProbes.ungrouped_decimals_and_exponents,
    RosterProbes.csv_and_xlsx_with_feedback,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="预注册的名单导入行为探针")
    parser.add_argument("--repo", type=Path, required=True, help="待测的仓库工作树")
    args = parser.parse_args()
    try:
        suite = RosterProbes(args.repo.resolve(strict=True))
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        print(json.dumps([False] * len(PROBES)))
        return 2

    results = []
    for number, probe in enumerate(PROBES, start=1):
        try:
            results.append(bool(probe(suite)))
        except Exception as exc:
            print(f"探针 {number} {type(exc).__name__}: {exc}", file=sys.stderr)
            results.append(False)
    print(json.dumps(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
