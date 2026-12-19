from __future__ import annotations

from pathlib import Path
import runpy
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_gb29141_build_keeps_production_and_existing_draft(tmp_path, monkeypatch):
    from tools import build_gb29141_2024 as builder

    monkeypatch.setattr(builder, "ROOT", tmp_path)
    monkeypatch.setattr(builder, "SOURCE_DIR", tmp_path)
    (tmp_path / builder.SOURCE_FILE).write_bytes(b"test source")
    production = tmp_path / "data" / "definitions" / "gb-29141-2024.json"
    production.parent.mkdir(parents=True)
    production.write_bytes(b"production")
    builder.main()
    draft = tmp_path / "work" / production.name
    assert "GB 29141-2024" in draft.read_text(encoding="utf-8")
    draft.write_bytes(b"edited")
    with pytest.raises(SystemExit, match="已保留原文件"):
        builder.main()
    assert draft.read_bytes() == b"edited"
    assert production.read_bytes() == b"production"


def test_draft_generator_keeps_existing_output_and_rejects_production_subtree(tmp_path, monkeypatch):
    from tools import prepare_next_scope_drafts as drafts

    current = tmp_path / "正式数据"
    current.mkdir()
    monkeypatch.setattr(drafts, "CURRENT", current)
    keep = tmp_path / "保留.txt"
    keep.write_bytes(b"original")
    for output in (tmp_path, current / "draft"):
        monkeypatch.setattr(sys, "argv", ["draft", "--source-dir", str(tmp_path), "--output", str(output)])
        with pytest.raises(SystemExit) as rejected:
            drafts.main()
        assert rejected.value.code == 2
        assert keep.read_bytes() == b"original"
        assert not (current / "draft").exists()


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


def test_refinement_tools_do_not_default_to_historical_scope() -> None:
    tools = ROOT / "tools"
    candidates = sorted(tools.glob("refine_*.py"))
    assert candidates
    for path in candidates:
        text = path.read_text(encoding="utf-8")
        assert "work/next-scope-65/data" not in text, path.name


def test_draft_generator_defaults_to_canonical_rebuild_workspace() -> None:
    text = (ROOT / "tools" / "prepare_next_scope_drafts.py").read_text(encoding="utf-8")
    assert 'default=ROOT / "work" / "next-scope-63"' in text
    assert 'data_dir / "scope-65.json"' not in text


@pytest.mark.parametrize(("script", "setting"), [
    ("prepare_next_scope_drafts.py", "SOURCE"),
    ("build_gb29141_2024.py", "SOURCE_DIR"),
    ("refine_gb29435_2025_rule.py", "SOURCE_DEFAULT_DIR"),
    ("refine_gb30185_rule.py", "SOURCE_DIR"),
    ("refine_gb30530_rule.py", "SOURCE_DIR"),
    ("refine_gb31823_rule.py", "SOURCE_DIR"),
])
def test_source_extractors_resolve_source_directory(script, setting, tmp_path, monkeypatch):
    path = str(ROOT / "tools" / script)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("UEBENCH_SOURCE_DIR", raising=False)
    assert runpy.run_path(path)[setting] == ROOT / "标准原文"
    external = tmp_path / "原文目录"
    monkeypatch.setenv("UEBENCH_SOURCE_DIR", str(external))
    assert runpy.run_path(path)[setting] == external


def test_review_tool_never_defaults_to_historical_scope() -> None:
    text = (ROOT / "tools" / "review_confirmed_rules.py").read_text(encoding="utf-8")
    assert 'data_dir / "scope-65.json"' not in text
    assert "不会默认使用历史scope-65.json" in text


def test_draft_generator_replays_all_remaining_specialized_refinements() -> None:
    text = (ROOT / "tools" / "prepare_next_scope_drafts.py").read_text(encoding="utf-8")
    expected = {
        "GB 32032-2024": 'refine_complex(data_dir, "GB 32032-2024")',
        "GB 32044-2015": 'refine_gb32044(data_dir)',
        "GB 32051-2024": 'refine_simple(data_dir, "GB 32051-2024")',
        "GB 36887-2018": 'refine_gb36887(data_dir)',
        "GB 36890-2018": 'refine_gb36890(data_dir)',
        "GB 40877-2021": 'refine_gb40877(data_dir)',
        "GB 40878-2021": 'refine_gb40878(data_dir)',
        "GB 45246-2025": 'refine_simple(data_dir, "GB 45246-2025")',
    }
    for number, marker in expected.items():
        assert marker in text, f"{number} 的专项精化脚本未接入草案生成器"


def test_release_build_checks_unified_development_library() -> None:
    text = (ROOT / "scripts" / "build_candidate.ps1").read_text(encoding="utf-8")
    assert "tools\\build_development_manifest.py" in text
    assert "--check" in text
