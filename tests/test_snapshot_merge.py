from __future__ import annotations

from pathlib import Path

from tools.compare_development_snapshots import compare_snapshots


def test_development_snapshots_have_a_single_canonical_scope() -> None:
    root = Path(__file__).resolve().parents[1]
    report = compare_snapshots(
        root / "standards" / "development" / "scope-63",
        root / "standards" / "development" / "scope-65",
        root / "data" / "standard-replacements.json",
    )
    assert report["valid"] is True
    assert report["comparison"]["canonical_only"] == ["GB 29141-2024", "GB 29435-2025"]
    assert report["comparison"]["unresolved_legacy_only"] == []
    assert report["merge_decision"].startswith("scope-63为当时的比较基准")

def test_canonical_snapshot_does_not_embed_legacy_scope_manifest() -> None:
    root = Path(__file__).resolve().parents[1] / "standards" / "development"
    canonical = root / "scope-63"
    legacy = root / "scope-65"

    assert not (canonical / "scope-65.json").exists()
    assert (legacy / "scope-65.json").exists()
    assert any((canonical / "retired-definitions").glob("*.json"))
def test_snapshot_report_uses_portable_paths() -> None:
    root = Path(__file__).resolve().parents[1]
    report = compare_snapshots(
        root / "standards" / "development" / "scope-63",
        root / "standards" / "development" / "scope-65",
        root / "data" / "standard-replacements.json",
    )
    assert report["canonical"]["root"] == "standards/development/scope-63"
    assert report["canonical"]["scope_file"] == "standards/development/scope-63/scope-63.json"
    assert report["legacy"]["root"] == "standards/development/scope-65"
