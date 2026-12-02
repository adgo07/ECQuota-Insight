from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from tools.build_source_zip import build_source_zip


def test_source_zip_contains_development_standard_baseline(tmp_path):
    output = tmp_path / "source.zip"

    build_source_zip(output)

    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())

    assert "standards/development/README.md" in names
    assert "standards/development/manifest.json" in names
    assert "standards/development/library-index.json" in names
    assert "standards/development/scope-63/scope-63.json" in names
    assert "standards/mappings/INDEX.md" in names
    assert any(name.startswith("data/definitions/") for name in names)
    assert ".github/workflows/windows-formal-release.yml" in names
    assert ".github/actions/install-locked-python/action.yml" in names


def test_extracted_source_has_real_spec_inputs(tmp_path):
    archive_path = build_source_zip(tmp_path / "source.zip")
    root = tmp_path / "extracted"
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(root)
    captured = {}
    class Stub:
        binaries = []
        pure = scripts = zipfiles = datas = []
    def analysis(entries, **kwargs):
        captured.update(entries=entries, **kwargs)
        return Stub()
    namespace = {"SPECPATH": str(root), "Analysis": analysis,
                 "PYZ": lambda *a, **k: Stub(), "EXE": lambda *a, **k: Stub(),
                 "COLLECT": lambda *a, **k: Stub()}
    spec = root / "uebench.spec"
    exec(compile(spec.read_text(encoding="utf-8"), spec.name, "exec"), namespace)
    for path in captured["entries"] + captured["runtime_hooks"]:
        assert Path(path).is_file(), path
    for path, _ in captured["datas"]:
        assert Path(path).exists(), path
    assert (root / "release/standard-packages/PIN.json").is_file()
    assert (root / ".gitattributes").is_file()


def test_source_zip_rejects_missing_real_entry(tmp_path, monkeypatch):
    import tools.build_source_zip as tool
    monkeypatch.setattr(tool, "project_root", lambda: tmp_path)
    with pytest.raises(SystemExit, match="run_uebench.py"):
        tool.build_source_zip(tmp_path / "must-not-exist.zip")
    assert not (tmp_path / "must-not-exist.zip").exists()


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 Git 验证本地忽略规则")
def test_source_zip_respects_git_ignore_rules(tmp_path, monkeypatch):
    import tools.build_source_zip as tool

    monkeypatch.setattr(tool, "project_root", lambda: tmp_path)
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    for name in tool.MANDATORY_ROOT_FILES:
        (tmp_path / name).write_bytes(b"input")
    (tmp_path / ".gitignore").write_text("*.log\n", encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "candidate.ps1").write_bytes(b"script")
    (scripts / "local.log").write_bytes(b"scratch")

    with zipfile.ZipFile(build_source_zip(tmp_path / "out.zip")) as archive:
        names = set(archive.namelist())
    assert "scripts/candidate.ps1" in names
    assert "scripts/local.log" not in names
