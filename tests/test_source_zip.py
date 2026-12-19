from __future__ import annotations

import shutil
import subprocess
import tomllib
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
    cache = root / "migrations" / "versions" / "__pycache__"
    cache.mkdir()
    (cache / "0001_initial.cpython-313.pyc").touch()
    captured = {}
    class Stub:
        binaries = []
        pure = scripts = zipfiles = datas = []
    def analysis(entries, **kwargs):
        captured.update(entries=entries, **kwargs)
        return Stub()
    def executable(*_args, **kwargs):
        captured["icon"] = kwargs["icon"]
        return Stub()
    namespace = {"SPECPATH": str(root), "Analysis": analysis,
                 "PYZ": lambda *a, **k: Stub(), "EXE": executable,
                 "COLLECT": lambda *a, **k: Stub()}
    spec = root / "uebench.spec"
    exec(compile(spec.read_text(encoding="utf-8"), spec.name, "exec"), namespace)
    for path in captured["entries"] + captured["runtime_hooks"]:
        assert Path(path).is_file(), path
    for path, _ in captured["datas"]:
        assert Path(path).exists(), path
    preview_source = "data/definitions/gb-29435-2025.json"
    preview_target = "uebench/resources/quota_previews"
    assert (str(root / preview_source), preview_target) in captured["datas"]
    wheel = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    includes = wheel["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert includes[preview_source] == f"{preview_target}/gb-29435-2025.json"
    migration_inputs = {
        Path(path).relative_to(root / "migrations").as_posix()
        for path, destination in captured["datas"]
        if destination.startswith("migrations")
    }
    assert migration_inputs == {
        "env.py", "script.py.mako",
        *(path.relative_to(root / "migrations").as_posix()
          for path in (root / "migrations" / "versions").glob("*.py")),
    }
    icon = root / "src" / "uebench" / "resources" / "uebench.ico"
    assert Path(captured["icon"]) == icon
    assert icon.is_file()
    assert not (root / "packaging" / "uebench.ico").exists()
    assert (root / "release/standard-packages/PIN.json").is_file()
    assert (root / ".gitattributes").is_file()


def test_source_zip_rejects_missing_real_entry(tmp_path, monkeypatch):
    import tools.build_source_zip as tool
    monkeypatch.setattr(tool, "project_root", lambda: tmp_path)
    with pytest.raises(SystemExit, match="run_uebench.py"):
        tool.build_source_zip(tmp_path / "must-not-exist.zip")
    assert not (tmp_path / "must-not-exist.zip").exists()


def test_source_zip_prunes_dependencies_and_preserves_previous_output(tmp_path, monkeypatch):
    import tools.build_source_zip as tool

    monkeypatch.setattr(tool, "project_root", lambda: tmp_path)
    for name in tool.MANDATORY_ROOT_FILES:
        (tmp_path / name).write_bytes(b"input")
    for folder in ("node_modules", "__pycache__"):
        dependency = tmp_path / "tools" / folder
        dependency.mkdir(parents=True)
        (dependency / "ignored.py").touch()
    output = tmp_path / "tools" / "source.zip"
    output.write_bytes(b"previous")
    with pytest.raises(SystemExit, match="不能覆盖"):
        build_source_zip(tmp_path / "run_uebench.py")
    assert (tmp_path / "run_uebench.py").read_bytes() == b"input"
    with monkeypatch.context() as patch:
        def interrupted(*args, **kwargs):
            raise OSError("interrupted")
        patch.setattr(zipfile.ZipFile, "write", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            build_source_zip(output)
    assert output.read_bytes() == b"previous"
    with zipfile.ZipFile(build_source_zip(output)) as archive:
        assert set(archive.namelist()) == tool.MANDATORY_ROOT_FILES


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
