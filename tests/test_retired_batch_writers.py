from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("build_original_draft_rules.py", "历史原文候选写入口已退役"),
        ("build_manual_draft_rules.py", "历史人工候选写入口已退役"),
        ("build_compilation_draft_rules.py", "历史汇编候选写入口已退役"),
    ],
)
def test_retired_draft_default_leaves_data_unchanged(tmp_path, script, message) -> None:
    data = tmp_path / "data"
    definitions = data / "definitions"
    definitions.mkdir(parents=True)
    catalog = data / "catalog.json"
    definition = definitions / "gb-29445-2025.json"
    catalog_bytes = b'{"standards": [{"number": "GB 29445-2025"}]}\n'
    definition_bytes = b'{"publication_status": "draft", "products": []}\n'
    catalog.write_bytes(catalog_bytes)
    definition.write_bytes(definition_bytes)

    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )

    assert result.returncode != 0
    assert message in result.stderr
    assert catalog.read_bytes() == catalog_bytes
    assert definition.read_bytes() == definition_bytes
