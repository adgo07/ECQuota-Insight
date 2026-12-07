from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_review_tool_never_defaults_to_historical_scope() -> None:
    text = (ROOT / "tools" / "review_confirmed_rules.py").read_text(encoding="utf-8")
    assert 'data_dir / "scope-65.json"' not in text
    assert "不会默认使用历史scope-65.json" in text


def test_release_build_checks_unified_development_library() -> None:
    text = (ROOT / "scripts" / "build_candidate.ps1").read_text(encoding="utf-8")
    assert "tools\\build_development_manifest.py" in text
    assert "--check" in text
