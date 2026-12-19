from pathlib import Path
import re


TEMPLATE = Path(__file__).resolve().parents[1] / "standards/mappings/templates/标准映射表模板.md"


def test_mapping_template_separates_version_approval_and_platform_precheck():
    content = TEMPLATE.read_text(encoding="utf-8")
    sections = {number: (title, body) for number, title, body in re.findall(
        r"^##\s+(\d+)\.\s+([^\n]+)\n(.*?)(?=^##\s|\Z)", content, re.MULTILINE | re.DOTALL,
    )}
    _, identity = sections["0"]
    fields = [(name.strip(), value.strip()) for name, value in re.findall(r"^\|([^|]+)\|([^|]+)\|", identity, re.MULTILINE)]
    names = {name for name, value in fields if value and not name.startswith("-")}
    required = ("standard_id", "映射版本", "文档状态", "批准人及证据", "现行批准版", "当前工作草稿", "软件阶段", "验收证据")
    assert [key for key in required if not any(key in name for name in names)] == []
    title, precheck = sections["1"]
    assert "Contract" in title
    anchors = ("业务仓SHA", "platform-lock中央锁定SHA", "Frozen Contract", "MUST/MUST NOT", "冲突及分类", "Standard Issue")
    assert [anchor for anchor in anchors if anchor not in precheck] == []
