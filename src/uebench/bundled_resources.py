"""定位应用随附的标准包、公钥和用户手册。"""

from __future__ import annotations

import sys
from pathlib import Path


PREFERRED_PACKAGE_FILENAME = "initial-standard-package-published.uebench"
PACKAGE_FILENAME_GLOB = "initial-standard-package-*.uebench"
PUBLIC_KEY_FILENAME = "update_public_key.pem"
RELEASE_PACKAGE_DIRECTORY = ("release", "standard-packages")
PACKAGED_RESOURCE_DIRECTORY = ("uebench", "resources")


def source_root() -> Path | None:
    """返回源码检出根目录；打包运行时返回 ``None``。"""
    if getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"):
        return None
    candidate = Path(__file__).resolve().parents[2]
    return candidate if (candidate / "src" / "uebench").is_dir() else None


def _packaged_resource_roots() -> list[Path]:
    """列出 PyInstaller 单文件和目录发行版的资源根。"""
    roots: list[Path] = []
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root is not None:
        base = Path(frozen_root)
        roots.extend([base, base / "_internal"])
    if getattr(sys, "frozen", False):
        executable_root = Path(sys.executable).resolve().parent
        roots.extend([executable_root, executable_root / "_internal"])
    return roots


def standard_package_candidates() -> list[Path]:
    """按打包布局或源码检出的既有优先级列出标准包候选路径。"""
    candidates: list[Path] = []
    for root in _packaged_resource_roots():
        resource_directory = root.joinpath(*PACKAGED_RESOURCE_DIRECTORY)
        candidates.append(resource_directory / PREFERRED_PACKAGE_FILENAME)
        candidates.extend(sorted(resource_directory.glob(PACKAGE_FILENAME_GLOB)))
    root = source_root()
    if root is not None:
        release_directory = root.joinpath(*RELEASE_PACKAGE_DIRECTORY)
        candidates.append(release_directory / PREFERRED_PACKAGE_FILENAME)
        candidates.extend(sorted(release_directory.glob(PACKAGE_FILENAME_GLOB)))
        candidates.extend(
            sorted(root.joinpath("src", *PACKAGED_RESOURCE_DIRECTORY).glob(PACKAGE_FILENAME_GLOB))
        )
    unique_candidates = {str(path): path for path in candidates}
    return list(unique_candidates.values())


def locate_standard_package() -> Path | None:
    """定位内置已签名标准包；找不到时返回 ``None``。"""
    return next((path for path in standard_package_candidates() if path.is_file()), None)


def locate_public_key() -> Path | None:
    """定位内置 Ed25519 公钥；找不到时返回 ``None``。"""
    candidates = [
        root.joinpath(*PACKAGED_RESOURCE_DIRECTORY) / PUBLIC_KEY_FILENAME
        for root in _packaged_resource_roots()
    ]
    root = source_root()
    if root is not None:
        candidates.append(root.joinpath("src", *PACKAGED_RESOURCE_DIRECTORY) / PUBLIC_KEY_FILENAME)
    candidates.append(Path(__file__).resolve().with_name("resources") / PUBLIC_KEY_FILENAME)
    return next((path for path in candidates if path.is_file()), None)


def locate_user_manual() -> Path | None:
    """返回安装版、便携版或源码对应的离线手册。"""
    root = source_root()
    if root is not None:
        directories = [root / "docs"]
    else:
        directories = [Path(sys.executable).resolve().parent / "文档"]
        directories.extend(bundle / "文档" for bundle in _packaged_resource_roots())
    candidates = [directory / "用户手册.md" for directory in directories]
    return next((path for path in candidates if path.is_file()), None)
