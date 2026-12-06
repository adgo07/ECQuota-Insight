"""为手工安装标准定义的测试构造独立应用。"""

from pathlib import Path

from uebench.bootstrap import AppContext, create_context


def create_isolated_context(
    root: Path,
    public_key_path: Path | None = None,
) -> AppContext:
    return create_context(
        root,
        public_key_path=public_key_path,
        enforce_standard_library_readiness=False,
    )
