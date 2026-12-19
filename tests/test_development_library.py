from __future__ import annotations

import json
from pathlib import Path

from tools.build_development_manifest import DELIVERY_SCOPE, validate_manifest


ROOT = Path(__file__).resolve().parents[1]


def test_unified_development_library_index_is_complete() -> None:
    path = ROOT / "standards" / "development" / "library-index.json"
    report = validate_manifest(path)
    assert report["valid"] is True
    assert report["current_standard_count"] == 63
    assert report["draft_standard_count"] == 16
    assert report["standard_count"] == 63

    payload = json.loads(path.read_text(encoding="utf-8"))
    entries = payload["standards"]
    keys = [(item["id"], item["version"], item["rule_revision"]) for item in entries]
    assert len(keys) == len(set(keys))
    scope = json.loads((ROOT / "data/delivery-scope.json").read_bytes())
    assert {item["id"] for item in entries if item["scope"] == "bundled"} == set(scope["bundled_definition_ids"])
    assert sum(item["scope"] == "draft" for item in entries) == 16
    assert payload["canonical_source"] == "data/definitions"
    assert payload["formal_evaluation_standard_ids"] == scope["formal_evaluation_standard_ids"]
    assert payload["comparison_snapshots"] == ["standards/development/scope-63", "standards/development/scope-65"]


def test_unified_development_library_does_not_make_snapshots_publish_inputs() -> None:
    payload = json.loads(
        (ROOT / "standards" / "development" / "library-index.json").read_text(encoding="utf-8")
    )
    assert all(
        item["definition_path"].startswith("data/definitions/")
        for item in payload["standards"]
    )


def test_development_manifest_points_to_current_inputs_and_historical_comparisons() -> None:
    development = ROOT / "standards" / "development"
    manifest = json.loads((development / "manifest.json").read_bytes())
    index = json.loads((development / "library-index.json").read_bytes())

    assert manifest["canonical_definition_source"] == index["canonical_source"]
    assert (ROOT / manifest["delivery_scope_file"]).resolve() == DELIVERY_SCOPE.resolve()
    assert [(development / name).relative_to(ROOT).as_posix() for name in manifest["legacy_scopes"]] == (
        index["comparison_snapshots"]
    )
    assert "formal_publish_requires" not in manifest, "开发索引不独立声明发布前提。"
