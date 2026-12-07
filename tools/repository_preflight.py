"""离线核对工作树身份与已取得的中央冻结文件。"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


BUSINESS_ORIGIN = "adgo07/ECQuota-Insight"
CENTRAL_ORIGIN = "adgo07/Qingzhou-contracts"
DEFAULT_BRANCH = "main"

_GITHUB_REMOTE = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([a-z0-9-]+/[a-z0-9_.-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)


class PreflightError(ValueError):
    pass


def _git(path: Path, *args: str, optional: bool = False) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        check=False, capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode and not optional:
        raise PreflightError(f"Git 无法执行 {' '.join(args)}（退出码 {result.returncode}）")
    return result.stdout.rstrip("\r\n")


def _github_identity(url: str) -> str:
    match = _GITHUB_REMOTE.fullmatch(url)
    return match.group(1).lower() if match else ""


def _verify_checkout(path: Path, expected: str) -> Path:
    root = Path(_git(path, "rev-parse", "--show-toplevel"))
    origin = _git(root, "remote", "get-url", "origin")
    if _github_identity(origin) != expected.lower():
        raise PreflightError(f"Git origin 与指定仓库 {expected} 不一致")
    return root


def _verify_central_lock(business: Path, central: Path) -> dict:
    lock = json.loads((business / "platform-lock.json").read_bytes())
    if not isinstance(lock, dict):
        raise PreflightError("平台锁必须是 JSON 对象")
    repository = lock.get("repository")
    revision = lock.get("commit_sha")
    if not isinstance(repository, str) or _github_identity(repository) != CENTRAL_ORIGIN.lower():
        raise PreflightError("平台锁中的中央仓身份有误")
    if lock.get("auto_follow_main") is not False:
        raise PreflightError("平台锁必须关闭自动跟随中央 main")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise PreflightError("平台锁必须记录完整中央提交 SHA")

    central_root = _verify_checkout(central, CENTRAL_ORIGIN)
    if _git(central_root, "cat-file", "-t", revision, optional=True) != "commit":
        raise PreflightError(f"中央工作树缺少锁定提交 {revision}")

    frozen_paths = []
    if lock.get("architecture_status") == "FROZEN":
        version = lock.get("architecture_version")
        frozen_paths.append(f"docs/architecture/ARCHITECTURE_V{version}_FROZEN.md")
    for contract in lock.values():
        if isinstance(contract, dict) and contract.get("status") == "FROZEN":
            frozen_paths.append(contract["path"])
            if "schema_path" in contract:
                frozen_paths.append(contract["schema_path"])
    for path in frozen_paths:
        if _git(central_root, "cat-file", "-t", f"{revision}:{path}", optional=True) != "blob":
            raise PreflightError(f"中央锁定提交缺少冻结文件 {path}")
    return {"root": central_root.as_posix(), "commit_sha": revision, "frozen_paths": frozen_paths}


def repository_preflight(workspace: Path, *, central: Path | None = None) -> dict:
    """报告已有 Git 状态，核对实际 origin 后才读取其他工作树资料。"""
    root = _verify_checkout(workspace, BUSINESS_ORIGIN)
    remote_default = f"refs/remotes/origin/{DEFAULT_BRANCH}"
    tracked = _git(root, "rev-parse", "--verify", "--quiet", remote_default, optional=True)
    local = _git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{DEFAULT_BRANCH}", optional=True)
    divergence = None
    if tracked and local:
        ahead, behind = map(int, _git(root, "rev-list", "--left-right", "--count", f"{local}...{tracked}").split())
        divergence = {"ahead": ahead, "behind": behind}
    return {
        "root": root.as_posix(),
        "repository": BUSINESS_ORIGIN,
        "branch": _git(root, "branch", "--show-current") or None,
        "head": _git(root, "rev-parse", "HEAD"),
        "status": _git(root, "status", "--short").splitlines(),
        "expected_default_branch": DEFAULT_BRANCH,
        "tracked_default_commit": tracked or None,
        "local_default_divergence": divergence,
        "central": _verify_central_lock(root, central) if central is not None else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="待检查的业务工作树")
    parser.add_argument("--central", type=Path, help="已取得锁定提交的中央工作树")
    args = parser.parse_args()
    try:
        report = repository_preflight(args.workspace, central=args.central)
    except (OSError, ValueError, KeyError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
