"""独立进程中重放跨端业务向量，禁止加载桌面、存储或网络服务。"""

import json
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
    from decimal import Decimal
    from uebench.application.coke_records import calculate_record
    from uebench.domain.engine import EvaluationEngine
    from uebench.domain.models import EvaluationRequest, StandardDefinition
    from tools.inspect_quota_trials import STANDARDS, inspect_standard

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
    for standard_id in sorted(STANDARDS):
        inspect_standard(standard_id)


def test_business_vectors_without_desktop_storage_or_network():
    env = dict(os.environ, PYTHONUTF8="1")
    subprocess.run([sys.executable, "-I", __file__], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    replay()
