"""独立进程中重放跨端业务向量，禁止加载桌面、存储或网络服务。"""

import json
from copy import deepcopy
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def replay():
    blocked = {"PySide6", "sqlalchemy", "sqlite3", "_sqlite3", "openpyxl", "docx", "alembic"}

    class OfflineImports:
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split(".", 1)[0] in blocked:
                raise RuntimeError(f"离线计算载入了外部组件：{fullname}")

    def audit(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "sqlite3.connect"}:
            raise RuntimeError(f"离线计算请求外部服务：{event}")

    sys.meta_path.insert(0, OfflineImports())
    sys.addaudithook(audit)
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from decimal import Decimal, localcontext
    from uebench.application.industry_benchmark import assess
    from uebench.application.coke_records import calculate_record
    from uebench.application.ledger_query import LedgerEntry, LedgerQuery, ledger_page
    from uebench.application.management_records import LedgerRow
    from uebench.domain.engine import EvaluationEngine
    from uebench.domain.models import EvaluationRequest, StandardDefinition
    from tools.inspect_quota_trials import STANDARDS, inspect_standard

    row = LedgerRow("正式记录", "甲厂", "2024-12-2025-01", "GB 29446-2019", "3级 · 4.5 kWh/t",
                    "2025-02-01", "one")
    criteria = LedgerQuery.model_validate_json('{"query":"ＧＢ２９４４６—２０１９","year":2025}')
    page = ledger_page([LedgerEntry.index(row)], criteria)
    assert json.loads(json.dumps(page))["items"][0]["key"] == "one"

    vectors = json.loads(Path(__file__).with_name("desktop_cases.json").read_bytes())
    for vector in vectors["cases"]:
        standard_id = vector["standard_id"]
        source = ROOT / "data/definitions" / f"{standard_id}.json"
        definition = StandardDefinition.model_validate_json(source.read_bytes())
        assert definition.source_sha256 == vector["standard_source_sha256"]
        assert definition.rule_revision == vector["rule_revision"]
        request = EvaluationRequest.model_validate(vector["request"])
        if standard_id == "gb-21342-2025":
            result = calculate_record(request, definition)
        else:
            result = EvaluationEngine().evaluate(definition, request)
        assert result.numeric_contract_version == vectors["numeric_contract_version"]
        assert result.numeric_profile_id == vectors["numeric_profile_id"]
        assert result.calculator_version == vector["calculator_version"]
        assert result.rule_snapshot_sha256 == vector["rule_snapshot_sha256"]
        expected = vector["expected"]
        indicator, = [item for item in result.results if item.indicator_id == expected["indicator_id"]]
        assert indicator.actual_value == Decimal(expected["actual"]), standard_id
        assert indicator.unit == expected["unit"] and indicator.grade.value == expected["grade"], standard_id
    inventory = {sid: inspect_standard(sid) for sid in sorted(STANDARDS)}
    for sid, standard in inventory.items():
        for metric in standard["metrics"]:
            verified = metric["verified_only_inputs"].get("detail", {})
            assert not verified.keys() & metric["basic_inputs"].get("detail", {}).keys(), (sid, metric["key"])
            for field, definition in verified.items():
                assert f"（{definition['unit']}" in metric["detail_inputs"][field], (sid, metric["key"], field)

    detail_cases = json.loads(Path(__file__).with_name("trial_detail_cases.json").read_bytes())
    assert {case["sid"] for case in detail_cases} == STANDARDS
    # 宿主程序可能修改 Decimal 精度，明细与判级必须使用产品自己的 Numeric Profile。
    with localcontext() as caller_context:
        caller_context.prec = 6
        for case in detail_cases:
            standard_id = case["sid"]
            filename = standard_id + ".json"
            source = ROOT / "data/definitions" / filename
            if not source.is_file():
                source = ROOT / "src/uebench/resources/edition_catalogue" / filename
            definition = StandardDefinition.model_validate_json(source.read_bytes())
            assert case["reference"] and case["expected"].keys() == case["grades"].keys()
            assert case["expected"]
            record = assess(definition, case["group"], case["entries"])
            items = {item.row_key: item for item in record.results}
            for key, expected in case["expected"].items():
                item = items[key]
                assert item.input_mode == "detail" and item.grade == case["grades"][key], (standard_id, key, item)
                assert Decimal(item.actual) == Decimal(expected), (standard_id, key, item.actual, expected)

            # 用同一工况的原始计量替换已知合计，并留下故意矛盾的旧显示值。
            # 两类填报分别进入产品入口，结果必须与同一组逐项预期一致。
            entries = deepcopy(case["entries"])
            if standard_id == "gb-30182-2013":
                entries["friction-energy--existing"]["detail"] = dict(
                    coal_heat="29308000", oil_heat="0", gas_heat="0", electricity="2600", output="2"
                )
            baseline = assess(definition, case["group"], entries)
            used_basic_inputs = False
            for metric in inventory[standard_id]["metrics"]:
                key = metric["key"]
                entry = entries.get(key, {})
                detail = entry.get("detail", {})
                for field, metadata in metric["verified_only_inputs"].get("detail", {}).items():
                    if field not in detail:
                        continue
                    forbidden = deepcopy(case["entries"])
                    forbidden[key]["basic_inputs"] = {"detail": {field: [
                        {"quantity": "90000", "unit": metadata["unit"], "mode": "converted"},
                    ]}}
                    if len(items) == 1:
                        try:
                            assess(definition, case["group"], forbidden)
                        except ValueError as exc:
                            assert "仅接受核定值" in str(exc), (standard_id, key)
                        else:
                            raise AssertionError((standard_id, key, field))
                        continue
                    rejected = {r.row_key: r for r in assess(definition, case["group"], forbidden).results}
                    invalid = rejected[key]
                    assert invalid.input_mode == "detail" and invalid.grade == "暂不能判定", (standard_id, key)
                    assert "仅接受核定值" in invalid.inputs["待补或待核"], (standard_id, key)
                    for other_key in items.keys() - {key}:
                        assert rejected[other_key].actual == items[other_key].actual, (standard_id, other_key)
                for field, recipe in metric["basic_inputs"].get("detail", {}).items():
                    if detail.get(field) in (None, ""):
                        continue
                    if recipe["operation"] == "energy" and Decimal(detail[field]) >= 0:
                        rows = [{"mode": "custom", "quantity": detail[field], "unit": "t",
                                 "coefficient": "0.001", "basis_unit": "kg"}]
                    elif standard_id == "gb-21346-2022" and field == "dc_total":
                        rows = [["200", "5"]]
                    else:
                        continue
                    entry.setdefault("basic_inputs", {}).setdefault("detail", {})[field] = rows
                    detail[field] = "99999999"
                    used_basic_inputs = True
            result = assess(definition, case["group"], entries)
            assert any(item.basic_inputs and item.actual != "—" for item in result.results) == used_basic_inputs, standard_id
            for actual, expected in zip(result.results, baseline.results, strict=True):
                assert (actual.row_key, actual.grade, actual.limits) == (
                    expected.row_key, expected.grade, expected.limits
                ), (standard_id, actual)
                if expected.actual != "—":
                    assert Decimal(actual.actual) == Decimal(expected.actual), standard_id
                if actual.basic_inputs:
                    assert any("基础量" in caption for caption in actual.inputs), standard_id


def test_business_vectors_without_desktop_storage_or_network():
    env = dict(os.environ, PYTHONUTF8="1")
    subprocess.run([sys.executable, "-I", __file__], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    replay()
