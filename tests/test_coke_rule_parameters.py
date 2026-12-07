"""规则载荷确实参与正式链；同版本未经核验的改值拒绝。"""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import pytest

from uebench.application.coke_records import calculate_record
from uebench.domain.coke_rules import parse_rule_parameters, verified_rule_payload
from uebench.domain.models import StandardDefinition
from tests.test_coke_records import sample


ROOT = Path(__file__).resolve().parents[1]


def test_approved_coke_mapping_preserves_original_body():
    mapping = ROOT / "standards/mappings/GB21342-2025/标准映射表_V1.1_审核稿.md"
    content = mapping.read_bytes().replace(b"\r\n", b"\n")
    title, _, sections = content.partition(b"\n\n")
    # 还原 fe0e821 的批准原稿，略过后来插在标题与第 0 节间的批准记录。
    _, first_section, body = sections.partition(b"\n## 0. ")
    approved_document = title + b"\n" + first_section + body
    assert hashlib.sha256(approved_document).hexdigest() == (
        "c92f98a5e05839f3c11bd2463bf70e5d1195ff2a8e8621fc81a5371629c84778"
    )


@pytest.mark.parametrize("path,value", [
    (("assessment", "external_adjustment"), "27"),
    (("assessment", "ovens", "top_charging", "mixed_fuel"), "9"),
    (("assessment", "wet_quenching"), "47"),
    (("version",), "unknown"),
    (("calculator_version",), "unknown"),
    (("source_sha256",), "f"*64),
])
def test_same_version_changed_parameters_rejected_before_calculation(path, value, monkeypatch):
    from uebench.application import coke_records
    request, snapshot = sample()
    target = snapshot.coke_rule_parameters
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    monkeypatch.setattr(coke_records, "assess_coke", lambda *a, **k: pytest.fail("非法规则不能进入计算"))
    with pytest.raises(ValueError, match="规则参数"):
        calculate_record(request, snapshot)


@pytest.mark.parametrize("change", ["missing", "extra", "float", "bool", "int"])
def test_rule_structure_strict(change):
    payload = verified_rule_payload()
    if change == "missing":
        del payload["assessment"]["age_boundaries"]
    elif change == "extra":
        payload["extra"] = "ignored"
    else:
        payload["assessment"]["external_adjustment"] = {"float":26.0, "bool":True, "int":26}[change]
    with pytest.raises(ValueError, match="规则参数"):
        parse_rule_parameters(payload)


def test_record_receives_snapshot_parameters_and_tracks_hash(monkeypatch):
    from uebench.application import coke_records
    from uebench.domain.gb21342 import assess_coke
    request, snapshot = sample()
    received = []
    def wrapped(inputs, **kwargs):
        received.append(kwargs["rule_parameters"].payload)
        return assess_coke(inputs, **kwargs)
    monkeypatch.setattr(coke_records, "assess_coke", wrapped)
    result = calculate_record(request, snapshot)
    assert received == [snapshot.coke_rule_parameters]
    assert result.coke_payload["rule_parameters_sha256"] == parse_rule_parameters(snapshot.coke_rule_parameters).sha256


def test_optional_field_does_not_change_existing_snapshot_serialization():
    from zipfile import ZipFile

    with ZipFile(ROOT / "tests/fixtures/standard-packages/2026.10-published.5.uebench") as archive:
        snapshot = StandardDefinition.model_validate_json(archive.read("definitions/gb-21342-2025-2025.json"))
    assert "coke_rule_parameters" not in snapshot.model_dump(mode="json")
    previous_shape = snapshot.model_dump(mode="json")
    previous_shape.pop("coke_rule_parameters", None)
    expected = hashlib.sha256(json.dumps(previous_shape, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert snapshot.snapshot_sha256() == expected
    approved = StandardDefinition.model_validate_json((ROOT / "data/definitions/gb-21342-2025.json").read_bytes())
    assert approved.coke_rule_parameters == verified_rule_payload()

