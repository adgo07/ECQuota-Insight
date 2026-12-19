from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_windows_evidence_keeps_prior_runs_and_unrelated_files(tmp_path, monkeypatch):
    from tools import windows_runtime_evidence as evidence

    keep = tmp_path / "保留.txt"
    keep.write_bytes(b"original")
    monkeypatch.setattr(evidence, "WORK_ROOT", tmp_path)
    monkeypatch.setattr(evidence, "BUNDLED_PACKAGE", tmp_path / "absent")
    monkeypatch.setattr(evidence, "run_part_a", lambda: evidence.RESULTS.update(part="a"))
    monkeypatch.setattr(evidence, "run_part_b", lambda: evidence.RESULTS.update(part="b"))
    assert evidence.main(["--part", "a"]) == 0
    first = evidence.WORK / "runtime-evidence.json"
    before = first.read_bytes()
    assert evidence.main(["--part", "b"]) == 0
    assert evidence.WORK != first.parent
    assert first.read_bytes() == before
    assert keep.read_bytes() == b"original"


def test_review_tool_never_defaults_to_historical_scope() -> None:
    text = (ROOT / "tools" / "review_confirmed_rules.py").read_text(encoding="utf-8")
    assert 'data_dir / "scope-65.json"' not in text
    assert "不会默认使用历史scope-65.json" in text


def test_release_build_checks_unified_development_library() -> None:
    text = (ROOT / "scripts" / "build_candidate.ps1").read_text(encoding="utf-8")
    assert "tools\\build_development_manifest.py" in text
    assert "--check" in text
