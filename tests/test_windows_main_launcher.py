import os
from pathlib import Path
import shutil
import subprocess
import venv

import pytest


@pytest.mark.skipif(os.name != "nt", reason="Windows 主线启动入口")
def test_launcher_uses_main_and_refuses_stale_or_changed_sources(tmp_path):
    main_tree = tmp_path / "主线 checkout"
    other_tree = tmp_path / "开发 checkout"
    main_tree.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(main_tree), *args], check=True,
            capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()

    git("init", "-b", "main")
    git("config", "user.name", "Launcher Test")
    git("config", "user.email", "launcher@example.test")
    package = main_tree / "src" / "uebench"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    entry = package / "main.py"
    entry.write_text("def main(): return 0\n", encoding="utf-8")
    launcher = "start-main.cmd"
    shutil.copyfile(Path(__file__).resolve().parents[1] / launcher, main_tree / launcher)
    git("add", "--", "src", launcher)
    git("-c", "commit.gpgsign=false", "commit", "-m", "main")
    initial = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", initial)
    git("worktree", "add", "-b", "development", str(other_tree))
    venv.EnvBuilder(with_pip=False).create(main_tree / ".venv")
    (other_tree / "src" / "uebench" / "main.py").write_text(
        "raise RuntimeError('wrong checkout')\n", encoding="utf-8",
    )

    def check():
        return subprocess.run(
            ["cmd.exe", "/d", "/c", launcher, "--check"], cwd=other_tree,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    result = check()
    assert result.returncode == 0, result.stdout + result.stderr
    assert initial in result.stdout
    assert str(entry) in result.stdout
    entry.write_text("raise RuntimeError('changed main')\n", encoding="utf-8")
    assert check().returncode != 0
    git("add", "--", "src")
    git("-c", "commit.gpgsign=false", "commit", "-m", "changed")
    assert check().returncode != 0
