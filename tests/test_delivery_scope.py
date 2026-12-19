from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from uebench.application.evaluation_support import SUPPORTED_EVALUATION_STANDARD_IDS
from tools.build_gb29446_package_revision import build_quota_only_package
from tools.check_delivery_scope import DEFINITIONS, PINNED_PACKAGE, ROOT, validate_scope
from tools.audit_release import audit_release
from tools.sync_catalogue_resource import SOURCE as CATALOGUE_SOURCE, TARGET as CATALOGUE_TARGET
from tools.promote_gb29435_2025 import main as retired_promoter_main
from tools.update_scope_46 import main as retired_scope_main


def test_current_signed_package_matches_explicit_bundled_scope() -> None:
    result = validate_scope(package_path=PINNED_PACKAGE)
    pin = json.loads(PINNED_PACKAGE.with_name("PIN.json").read_bytes())
    assert result["bundled_count"] == pin["standard_count"]
    assert result["formal_evaluation_count"] == len(SUPPORTED_EVALUATION_STANDARD_IDS)


def test_new_package_cannot_carry_legacy_equipment_efficiency_definition():
    package = ROOT / "tests/fixtures/standard-packages/2026.11-published.1.uebench"
    with pytest.raises(ValueError, match="新签包仅接受国家单位产品能耗限额标准"):
        validate_scope(package_path=package)


def test_cleanup_dry_run_verifies_parent_without_key_or_output(tmp_path):
    package = ROOT / "tests/fixtures/standard-packages/2026.11-published.1.uebench"
    output = tmp_path / "cleanup.uebench"
    report = build_quota_only_package(
        package, None, output, data_version="2026.11-published.2", minimum_app_version="0.2.0",
        package_id="quota-only-test", dry_run=True,
    )
    with zipfile.ZipFile(package) as archive:
        parent = json.loads(archive.read("manifest.json"))
        equipment = json.loads(archive.read(report["removed_members"][0]))
    assert equipment["id"] == "gb-47834-2026"
    assert report["standard_count"] == parent["standard_count"] - 1
    assert report["rule_count"] == parent["rule_count"] - sum(len(p["indicators"]) for p in equipment["products"])
    assert not report["signed"] and not output.exists()


def test_development_definition_requires_a_product_energy_quota(tmp_path):
    copied = tmp_path / "definitions"
    shutil.copytree(DEFINITIONS, copied)
    path = copied / "gb-21345-2024.json"
    definition = json.loads(path.read_bytes())
    definition["title"] = "用能单位能源计量器具配备和管理通则"
    path.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="开发标准不属于国家单位产品能耗限额"):
        validate_scope(definitions_dir=copied)


def test_preview_catalogue_is_derived_from_definition() -> None:
    assert CATALOGUE_TARGET.read_bytes() == CATALOGUE_SOURCE.read_bytes()


def test_retired_scope_writer_refuses_to_run(monkeypatch) -> None:
    def reject_write(*args, **kwargs):
        pytest.fail("退役命令尝试写入文件")

    monkeypatch.setattr(Path, "write_text", reject_write)
    monkeypatch.setattr(Path, "write_bytes", reject_write)
    monkeypatch.setattr(shutil, "move", reject_write)
    with pytest.raises(SystemExit, match="已退役.*scope-63"):
        retired_promoter_main()
    with pytest.raises(SystemExit, match="已退役.*GB 47834"):
        retired_scope_main()


def test_sixteen_drafts_do_not_enter_bundled_or_formal_scope(tmp_path: Path) -> None:
    copied = tmp_path / "definitions"
    shutil.copytree(DEFINITIONS, copied)
    candidates = ROOT / "standards/development/scope-63/definitions"
    for path in candidates.glob("*.json"):
        target = copied / path.name
        if not target.exists() and path.stem != "gb-47834-2026":
            shutil.copyfile(path, target)
    result = validate_scope(definitions_dir=copied, package_path=PINNED_PACKAGE)
    assert result == validate_scope(package_path=PINNED_PACKAGE)
    assert result["draft_count"] == 16


def test_draft_cannot_be_placed_on_bundled_list(tmp_path: Path) -> None:
    copied = tmp_path / "definitions"
    shutil.copytree(DEFINITIONS, copied)
    candidate = ROOT / "standards/development/scope-63/definitions/gb-21345-2024.json"
    shutil.copyfile(candidate, copied / candidate.name)
    scope = tmp_path / "scope.json"
    original = ROOT / "data/delivery-scope.json"
    import json
    payload = json.loads(original.read_text(encoding="utf-8"))
    index = payload["bundled_definition_ids"].index("gb-21252-2023")
    payload["bundled_definition_ids"][index] = candidate.stem
    scope.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="(草稿不得进入随包清单|非随包定义须保持 draft)"):
        validate_scope(scope_path=scope, definitions_dir=copied)


def test_artifact_audit_rejects_delivery_workbook(tmp_path: Path) -> None:
    (tmp_path / "误入交付的模板.xlsx").write_bytes(b"legacy")
    report = audit_release(tmp_path)
    assert report["no_excel_workbook"] == {"valid": False, "files_present": ["误入交付的模板.xlsx"]}
    assert any("不得包含 Excel 工作簿" in error for error in report["errors"])
