"""文件型 ZIP 成员的共用名称检查。"""

from pathlib import PurePosixPath


def is_safe_archive_path(name: str) -> bool:
    """检查 ZIP 相对路径；读取 ZIP 时使用归一化前的 ``ZipInfo.orig_filename``。"""
    path = PurePosixPath(name)
    return (
        bool(path.parts)
        and not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in name
        and "\x00" not in name
        and ":" not in path.parts[0]
    )


def is_safe_archive_file_name(name: str) -> bool:
    return not name.endswith("/") and is_safe_archive_path(name)
