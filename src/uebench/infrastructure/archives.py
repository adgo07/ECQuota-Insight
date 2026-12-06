"""标准包和备份包共用的 ZIP 成员检查和内容校验。"""

import hashlib
from collections import Counter
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import BinaryIO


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
    return is_safe_archive_path(name) and name == PurePosixPath(name).as_posix()


def duplicate_names(names: Iterable[str]) -> list[str]:
    return sorted(name for name, count in Counter(names).items() if count > 1)


def stream_sha256(source: BinaryIO, destination: BinaryIO | None = None) -> str:
    """在读取内容时计算哈希，可同时将读取的字节写入目标。"""
    digest = hashlib.sha256()
    while chunk := source.read(1024 * 1024):
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return stream_sha256(source)
