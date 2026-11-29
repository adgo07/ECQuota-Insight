from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from tools.check_delivery_scope import DEFINITIONS, PINNED_PACKAGE, ROOT, validate_scope
from tools.audit_release import audit_release
from tools.sync_catalogue_resource import SOURCE as CATALOGUE_SOURCE, TARGET as CATALOGUE_TARGET
from tools.promote_gb29435_2025 import main as retired_promoter_main


def test_current_signed_package_matches_explicit_bundled_scope() -> None:
    result = validate_scope(package_path=PINNED_PACKAGE)
    assert result["bundled_count"] == 48
    assert result["formal_evaluation_count"] == 2


def test_new_package_cannot_carry_legacy_equipment_efficiency_definition(tmp_path):
    package = tmp_path / "new.uebench"
    shutil.copyfile(PINNED_PACKAGE, package)
    with zipfile.ZipFile(package, "a") as archive:
        archive.comment = b"new package bytes"
    with pytest.raises(ValueError, match="新签包仅接受国家单位产品能耗限额标准"):
        validate_scope(package_path=package)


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


def test_retired_scope_writer_refuses_to_run() -> None:
    with pytest.raises(SystemExit, match="writer已退役"):
        retired_promoter_main()


def test_sixteen_drafts_do_not_enter_bundled_or_formal_scope(tmp_path: Path) -> None:
    copied = tmp_path / "definitions"
    shutil.copytree(DEFINITIONS, copied)
    candidates = ROOT / "standards/development/scope-63/definitions"
    for path in candidates.glob("*.json"):
        target = copied / path.name
        if not target.exists():
            shutil.copyfile(path, target)
    result = validate_scope(definitions_dir=copied, package_path=PINNED_PACKAGE)
    assert result == {"definition_count": 64, "bundled_count": 48,
                      "formal_evaluation_count": 2, "draft_count": 16}


def test_draft_cannot_be_placed_on_bundled_list(tmp_path: Path) -> None:
    copied = tmp_path / "definitions"
    shutil.copytree(DEFINITIONS, copied)
    candidate = ROOT / "standards/development/scope-63/definitions/gb-21345-2024.json"
    shutil.copyfile(candidate, copied / candidate.name)
    scope = tmp_path / "scope.json"
    original = ROOT / "data/delivery-scope.json"
    import json
    payload = json.loads(original.read_text(encoding="utf-8"))
    payload["bundled_definition_ids"][0] = candidate.stem
    scope.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="(草稿不得进入随包清单|非随包定义须保持 draft)"):
        validate_scope(scope_path=scope, definitions_dir=copied)


def test_artifact_audit_rejects_delivery_workbook(tmp_path: Path) -> None:
    (tmp_path / "误入交付的模板.xlsx").write_bytes(b"legacy")
    report = audit_release(tmp_path)
    assert report["no_excel_workbook"] == {"valid": False, "files_present": ["误入交付的模板.xlsx"]}
    assert any("不得包含 Excel 工作簿" in error for error in report["errors"])
