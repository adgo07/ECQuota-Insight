"""经 BatchRoster 真实入口核验名单 CSV 的 8 项行为。"""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


HEADER = "企业名称,所属行业\n"
OPEN_QUOTE = HEADER + '甲,煤炭\n"乙,水泥\n丙,焦化\n'
AFTER_QUOTE = HEADER + '"甲"x,煤炭\n'


def probe_checkout(checkout):
    source = checkout.resolve() / "src"
    sys.path.insert(0, str(source))
    from uebench.application import batch_roster

    if not Path(batch_roster.__file__).resolve().is_relative_to(source):
        raise RuntimeError("未从试验工作树载入名单模块")
    BatchRoster, RosterImportError = batch_roster.BatchRoster, batch_roster.RosterImportError

    def load_file(directory, text, *, encoding="utf-8"):
        path = directory / "名单.csv"
        path.write_bytes(text.encode(encoding))
        return path

    def valid_file(directory, text, names, *, encoding="utf-8"):
        roster = BatchRoster(directory / "名单.json")
        feedback = roster.import_file(load_file(directory, text, encoding=encoding), [])
        assert feedback.added == len(names) and not feedback.invalid, feedback.details()
        reloaded = BatchRoster(roster.path)
        assert [row.organization for row in reloaded.rows] == names, reloaded.rows

    def reject_file(directory, text):
        roster = BatchRoster(directory / "名单.json")
        try:
            roster.import_file(load_file(directory, text), [])
        except RosterImportError as error:
            assert "无法读取企业名单" in str(error), str(error)
        else:
            names = [row.organization for row in roster.rows]
            raise AssertionError(f"坏引号已导入，企业名称 {names!r}")
        assert not roster.path.exists() and not roster.rows

    def preserve_existing(directory):
        roster = BatchRoster(directory / "名单.json")
        roster.import_text("留存企业", [])
        before = roster.path.read_bytes()
        try:
            roster.import_file(load_file(directory, OPEN_QUOTE), [])
        except RosterImportError:
            pass
        assert roster.path.read_bytes() == before, "坏文件改变了既有名单"
        assert [row.organization for row in roster.rows] == ["留存企业"]

    def valid_paste(directory):
        roster = BatchRoster(directory / "名单.json")
        feedback = roster.import_text('企业名称\t所属行业\n"甲,乙"\t煤炭\n', [])
        assert feedback.added == 1 and not feedback.invalid
        assert BatchRoster(roster.path).rows[0].organization == "甲,乙"

    cases = {
        "unclosed_quote_rejected": lambda d: reject_file(d, OPEN_QUOTE),
        "text_after_quote_rejected": lambda d: reject_file(d, AFTER_QUOTE),
        "existing_roster_preserved": preserve_existing,
        "quoted_comma_roundtrip": lambda d: valid_file(d, HEADER + '"甲,乙",煤炭\n', ["甲,乙"]),
        "doubled_quote_roundtrip": lambda d: valid_file(d, HEADER + '"甲""乙",煤炭\n', ['甲"乙']),
        "multiline_roundtrip": lambda d: valid_file(d, HEADER + '"甲\n乙",煤炭\n丙,焦化\n', ["甲\n乙", "丙"]),
        "tab_paste_roundtrip": valid_paste,
        "gb18030_roundtrip": lambda d: valid_file(d, HEADER + '"甲,乙",煤炭\n', ["甲,乙"], encoding="gb18030"),
    }
    results = {}
    for name, case in cases.items():
        try:
            with TemporaryDirectory() as directory:
                case(Path(directory))
        except Exception as error:
            results[name] = {"passed": False, "detail": f"{type(error).__name__}: {error}"}
        else:
            results[name] = {"passed": True}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe_checkout(args.checkout), ensure_ascii=False, indent=2))
