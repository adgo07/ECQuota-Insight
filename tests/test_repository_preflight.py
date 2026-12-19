import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools.repository_preflight import PreflightError, repository_preflight


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/repository_preflight.py"
BUSINESS_URL = "https://github.com/adgo07/ECQuota-Insight.git"
CENTRAL_URL = "git@github.com:adgo07/Qingzhou-contracts.git"
FROZEN_FILE = "contracts/example/FROZEN.md"


def git(path: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(path), *args], encoding="utf-8",
    ).strip()


def init_checkout(path: Path, url: str) -> str:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    (path / FROZEN_FILE).parent.mkdir(parents=True)
    (path / FROZEN_FILE).write_text("frozen evidence\n", encoding="utf-8")
    git(path, "add", ".")
    git(path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    git(path, "remote", "add", "origin", url)
    return git(path, "rev-parse", "HEAD")


def write_lock(business: Path, revision: str) -> None:
    (business / "platform-lock.json").write_text(json.dumps({
        "repository": "https://github.com/adgo07/Qingzhou-contracts.git",
        "commit_sha": revision,
        "auto_follow_main": False,
        "numeric_contract": {"status": "FROZEN", "path": FROZEN_FILE},
    }), encoding="utf-8")


def test_preflight_reads_git_not_directory_name_and_reports_local_state(tmp_path):
    checkout = tmp_path / "任意工作目录"
    head = init_checkout(checkout, BUSINESS_URL)
    git(checkout, "update-ref", "refs/remotes/origin/main", head)
    git(checkout, "checkout", "-qb", "work")
    (checkout / "new.txt").write_text("local work", encoding="utf-8")

    report = repository_preflight(checkout / "contracts")
    assert report["root"] == checkout.as_posix()
    assert report["branch"] == "work"
    assert report["head"] == report["tracked_default_commit"] == head
    assert report["local_default_divergence"] == {"ahead": 0, "behind": 0}
    assert report["status"] == ["?? new.txt"]


def test_preflight_command_blocks_wrong_actual_origin(tmp_path):
    checkout = tmp_path / "ECQuota-Insight"
    init_checkout(checkout, BUSINESS_URL)
    git(checkout, "remote", "set-url", "origin", "https://github.com/another/ECQuota-Insight.git")

    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(TOOL), "--workspace", str(checkout)],
        capture_output=True, encoding="utf-8",
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert "BLOCKED:" in result.stderr and "adgo07/ECQuota-Insight" in result.stderr


def test_preflight_command_accepts_detached_pr_head_with_canonical_base_origin(tmp_path):
    checkout = tmp_path / "checkout"
    base = init_checkout(checkout, BUSINESS_URL)
    git(checkout, "update-ref", "refs/remotes/origin/main", base)
    git(checkout, "checkout", "--detach", "-q", base)
    git(checkout, "branch", "-D", "main")
    git(checkout, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
        "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "pull request head")

    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(TOOL), "--workspace", str(checkout)],
        capture_output=True, encoding="utf-8", check=True,
    )
    report = json.loads(result.stdout)
    assert report["branch"] is None
    assert report["head"] == git(checkout, "rev-parse", "HEAD") != base
    assert report["tracked_default_commit"] == base
    assert report["local_default_divergence"] is None
    assert report["status"] == []


def test_central_frozen_files_are_read_from_the_lock_not_checkout_head(tmp_path):
    business = tmp_path / "business"
    central = tmp_path / "separate-platform"
    init_checkout(business, BUSINESS_URL)
    locked_sha = init_checkout(central, CENTRAL_URL)
    git(central, "rm", "-q", FROZEN_FILE)
    git(central, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
        "-c", "commit.gpgsign=false", "commit", "-qm", "remove frozen file from newer HEAD")

    write_lock(business, locked_sha)
    assert repository_preflight(business, central=central)["central"]["commit_sha"] == locked_sha
    write_lock(business, git(central, "rev-parse", "HEAD"))
    with pytest.raises(PreflightError, match="锁定提交缺少冻结文件"):
        repository_preflight(business, central=central)
    write_lock(business, "f" * 40)
    with pytest.raises(PreflightError, match="缺少锁定提交"):
        repository_preflight(business, central=central)

    write_lock(business, locked_sha)
    git(central, "remote", "set-url", "origin", "git@github.com:someone/Qingzhou-contracts.git")
    with pytest.raises(PreflightError, match="Git origin"):
        repository_preflight(business, central=central)
