"""试算记录的新旧格式和离线构建证据。"""
import hashlib
import json
from pathlib import Path

import pytest
from docx import Document
from pydantic import BaseModel, Field, ValidationError

from uebench import __version__
from uebench.application import trial_provenance
from uebench.application.industry_benchmark import (
    INDUSTRY_NUMERIC_BEHAVIOR_VERSION, IndustrySnapshot, assess, load_rules, product_groups,
)
from uebench.domain.models import StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter


ROOT = Path(__file__).resolve().parents[1]


class LegacyIndustryFormat(BaseModel):
    # 保存轨迹之前的读取器按这个格式字段拒绝新版本。
    format_version: str = Field(pattern=r"^uebench\.industry\.[123]$")


@pytest.fixture(autouse=True)
def clear_build_cache():
    trial_provenance.current_trial_build.cache_clear()
    yield
    trial_provenance.current_trial_build.cache_clear()


def _trial():
    standard = StandardDefinition.model_validate_json(
        (ROOT / "data" / "definitions" / "gb-30185-2025.json").read_bytes()
    )
    groups = product_groups(load_rules(standard)[0])
    group, rows = next(iter(groups.items()))
    return assess(standard, group, {row["key"]: {"value": "3000"} for row in rows})


def test_trial_rule_source_cannot_claim_the_approved_cement_rule():
    trial = _trial()
    assert trial.rule_source == "bundled_trial"
    payload = trial.model_dump(mode="json", exclude_unset=True)
    payload["rule_source"] = "approved_cement"
    with pytest.raises(ValidationError, match="试算规则来源与保存的标准版本不一致"):
        IndustrySnapshot.model_validate(payload)
    payload.pop("rule_source")
    historical = IndustrySnapshot.model_validate(payload)
    assert historical.rule_source is None
    assert "未注明规则来源" in historical.rule_source_note


def test_source_identity_tracks_actual_python_content_without_using_stale_sidecar(tmp_path, monkeypatch):
    package = tmp_path / "uebench"
    (package / "domain").mkdir(parents=True)
    recipe = package / "domain" / "recipe.py"
    recipe.write_bytes(b"FACTOR = 2\r\n")
    monkeypatch.setattr(trial_provenance, "files", lambda _package: package)
    monkeypatch.setattr(trial_provenance.sys, "frozen", False, raising=False)
    monkeypatch.setattr(
        trial_provenance, "identity_file_candidates",
        lambda: pytest.fail("源码运行不得查询之前打包生成的身份"),
    )
    first = _trial().build_identity
    assert first.kind == "source" and first.product_version == __version__
    assert first.candidate_id is None and first.source_commit is None and first.release_tag is None

    recipe.write_bytes(b"FACTOR = 2\n")
    trial_provenance.current_trial_build.cache_clear()
    assert _trial().build_identity == first

    recipe.write_bytes(b"FACTOR = 4\n")
    assert _trial().build_identity == first  # 同一进程不重复扫描文件
    trial_provenance.current_trial_build.cache_clear()
    assert _trial().build_identity.content_sha256 != first.content_sha256


@pytest.mark.parametrize(("channel", "candidate", "tag"), [
    ("candidate", "rc-aaaaaaa", None),
    ("formal-release", None, f"v{__version__}"),
])
def test_embedded_identity_is_kept_when_opened_in_another_build(tmp_path, monkeypatch, channel, candidate, tag):
    identity_file = tmp_path / "build-identity.json"
    identity_file.write_text(json.dumps({
        "schema": "ecq.build-identity.v1", "product_version": __version__,
        "build_channel": channel, "candidate_id": candidate, "release_tag": tag,
        "source_commit": "a" * 40, "source_dirty": False,
        "build_time_utc": "2026-11-29T00:00:00Z",
    }), encoding="utf-8")
    monkeypatch.setattr(trial_provenance.sys, "frozen", True, raising=False)
    monkeypatch.setattr(trial_provenance, "identity_file_candidates", lambda: [identity_file])
    record = _trial()
    assert record.format_version == "uebench.industry.4"
    assert record.numeric_behavior_version == INDUSTRY_NUMERIC_BEHAVIOR_VERSION
    identity = record.build_identity
    assert (identity.kind, identity.build_channel, identity.candidate_id, identity.release_tag) == (
        "embedded", channel, candidate, tag,
    )
    serialized = record.model_dump_json(exclude_unset=True)
    with pytest.raises(ValidationError, match="format_version"):
        LegacyIndustryFormat.model_validate_json(serialized)

    loaded = json.loads(identity_file.read_text(encoding="utf-8"))
    loaded["source_commit"] = "b" * 40
    identity_file.write_text(json.dumps(loaded), encoding="utf-8")
    trial_provenance.current_trial_build.cache_clear()
    assert _trial().build_identity.source_commit == "b" * 40

    restored = IndustrySnapshot.model_validate_json(serialized)
    assert restored == record
    report = WordReportWriter().write_industry(restored, tmp_path / "试算.docx")
    content = "\n".join(p.text for p in Document(report).paragraphs)
    assert identity.source_commit in content
    assert loaded["source_commit"] not in content
    assert (candidate or tag) in content
    assert record.numeric_behavior_version in content


def test_frozen_build_without_metadata_uses_running_executable(tmp_path, monkeypatch):
    executable = tmp_path / "UEBench.exe"
    executable.write_bytes(b"installed executable")
    sidecar = tmp_path / "release-build-info.json"
    sidecar.write_text('{"candidate_id": "unrelated-build"}', encoding="utf-8")
    monkeypatch.setattr(trial_provenance.sys, "frozen", True, raising=False)
    monkeypatch.setattr(trial_provenance.sys, "executable", str(executable))
    monkeypatch.setattr(trial_provenance, "identity_file_candidates", lambda: [sidecar])
    identity = trial_provenance.current_trial_build()
    assert identity.kind == "executable" and identity.candidate_id is None
    assert identity.content_sha256 == hashlib.sha256(executable.read_bytes()).hexdigest()


@pytest.mark.parametrize("version", [1, 2, 3])
def test_legacy_snapshot_roundtrips_without_backfilling_build_fields(version):
    saved = _trial().model_dump(mode="json")
    saved["format_version"] = f"uebench.industry.{version}"
    saved.pop("build_identity")
    saved.pop("numeric_behavior_version")
    saved["historical_metadata"] = {"extra": "保留原档"}
    saved["results"][0]["historical_detail"] = "保留原值"
    restored = IndustrySnapshot.model_validate(saved)
    assert restored.build_identity is None and restored.numeric_behavior_version is None
    assert json.loads(restored.model_dump_json(exclude_unset=True)) == saved


def test_resaving_v3_raw_inputs_prevents_older_readers_from_dropping_them(tmp_path):
    original = _trial().model_dump(mode="json", exclude_unset=True)
    original["format_version"] = "uebench.industry.3"
    original.pop("build_identity")
    original.pop("numeric_behavior_version")
    original["results"][0]["basic_inputs"] = {"detail": {"energy": [["10.00", "2.0"]]}}
    original["results"][0]["share_quantities"] = {"process": {"output": "100.00"}}
    legacy = IndustrySnapshot.model_validate(original)
    saved = legacy.saved_json()
    assert legacy.format_version == "uebench.industry.3"
    with pytest.raises(ValidationError, match="format_version"):
        LegacyIndustryFormat.model_validate_json(saved)

    upgraded = IndustrySnapshot.model_validate_json(saved)
    assert upgraded.build_identity is None and upgraded.numeric_behavior_version is None
    assert json.loads(saved) == {
        **original, "format_version": "uebench.industry.4",
        "legacy_format_version": "uebench.industry.3",
    }
    assert upgraded.saved_json() == saved
    report = WordReportWriter().write_industry(upgraded, tmp_path / "试算.docx")
    content = "\n".join(p.text for p in Document(report).paragraphs)
    assert "原记录为第 3 版，计算时的软件构建身份未记录" in content
    assert original["rule_revision"] in content


def test_new_format_rejects_missing_provenance_and_unsupported_version():
    saved = _trial().model_dump()
    missing = saved.copy()
    missing.pop("build_identity")
    with pytest.raises(ValidationError, match="缺少构建身份或数值行为版本"):
        IndustrySnapshot.model_validate(missing)
    with pytest.raises(ValidationError, match="format_version"):
        IndustrySnapshot.model_validate({**saved, "format_version": "uebench.industry.5"})
