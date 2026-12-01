"""构造试算发生时的离线软件身份。"""
from __future__ import annotations

import hashlib
import re
import sys
from functools import cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from uebench import __version__
from uebench.application.build_identity import (
    BUILD_IDENTITY_FILENAME,
    BUILD_IDENTITY_SCHEMA,
    UNKNOWN_BUILD_IDENTITY,
    identity_file_candidates,
    read_build_identity,
)


class TrialBuildIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["embedded", "source", "executable", "unavailable"]
    product_version: str = Field(min_length=1)
    build_channel: str | None = None
    candidate_id: str | None = None
    release_tag: str | None = None
    source_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    source_dirty: bool | None = None
    build_time_utc: str | None = None
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def require_identity_evidence(self) -> TrialBuildIdentity:
        if self.kind == "embedded" and not (self.source_commit and self.build_time_utc):
            raise ValueError("嵌入构建身份缺少源码提交或构建时间")
        if self.kind in {"source", "executable"} and self.content_sha256 is None:
            raise ValueError("构建身份缺少内容指纹")
        return self


def _source_files(root: Traversable, prefix: str = ""):
    for entry in sorted(root.iterdir(), key=lambda child: child.name):
        if entry.is_file() and entry.name.endswith(".py"):
            yield prefix + entry.name, entry
        elif entry.is_dir() and entry.name != "__pycache__":
            yield from _source_files(entry, prefix + entry.name + "/")


def _source_sha256(package: Traversable) -> str | None:
    digest = hashlib.sha256()
    found = False
    for name, entry in _source_files(package):
        found = True
        data = entry.read_bytes().replace(b"\r\n", b"\n")
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest() if found else None


def _available(value: str | None) -> str | None:
    return value if value and value != UNKNOWN_BUILD_IDENTITY else None


@cache
def current_trial_build() -> TrialBuildIdentity:
    """在进程内缓存代码身份。构建候选旁车仅用于原有诊断读取。"""
    if getattr(sys, "frozen", False):
        for path in identity_file_candidates():
            if path.name != BUILD_IDENTITY_FILENAME:
                continue
            identity = read_build_identity(path)
            commit = identity.source_commit.lower()
            build_time = _available(identity.build_time_utc)
            if (identity.schema == BUILD_IDENTITY_SCHEMA
                    and _available(identity.product_version) in (None, __version__)
                    and re.fullmatch(r"[0-9a-f]{40}", commit) and build_time):
                return TrialBuildIdentity(
                    kind="embedded", product_version=__version__,
                    build_channel=identity.build_channel, candidate_id=_available(identity.candidate_id),
                    release_tag=identity.release_tag, source_commit=commit,
                    source_dirty=identity.source_dirty, build_time_utc=build_time,
                )
        try:
            with open(sys.executable, "rb") as executable:
                digest = hashlib.file_digest(executable, "sha256").hexdigest()
            return TrialBuildIdentity(kind="executable", product_version=__version__, content_sha256=digest)
        except OSError:
            pass
    else:
        try:
            digest = _source_sha256(files("uebench"))
            if digest is not None:
                return TrialBuildIdentity(kind="source", product_version=__version__, content_sha256=digest)
        except OSError:
            pass
    return TrialBuildIdentity(kind="unavailable", product_version=__version__)
