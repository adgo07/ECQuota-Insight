"""单位产品能耗限额的应用范围。旧包和历史快照仍可按原身份读取。"""

import re
from unicodedata import normalize

from uebench.domain.models import StandardDefinition


OUTSIDE_SCOPE_MESSAGE = "该标准不属于单位产品能耗限额软件的适用范围。"
_EXCLUDED_IDS = frozenset({"gb-47834-2026"})
_NATIONAL_STANDARD = re.compile(r"GB(?:/T)?\s*\d+(?:\.\d+)?\s*[-—–－]\s*\d{4}", re.IGNORECASE)
_QUOTA_TITLE = re.compile(r"单位产品(?:能源消耗|能耗|电力消耗|电能消耗|电耗)限额$")
_EXCLUDED_TITLE_TERMS = ("能效限定", "能效等级", "能源效率", "设备能效", "碳排放", "温室气体", "碳足迹")


def is_in_product_scope(standard: StandardDefinition | str) -> bool:
    """已知排除项可按 ID 提前识别，实际定义还需检查标准名称。"""
    if isinstance(standard, str):
        return standard not in _EXCLUDED_IDS
    number = normalize("NFKC", standard.number).strip()
    if standard.id in _EXCLUDED_IDS or _NATIONAL_STANDARD.fullmatch(number) is None:
        return False
    title = "".join(normalize("NFKC", standard.title).split())
    if any(term in title for term in _EXCLUDED_TITLE_TERMS):
        return False
    if re.match(r"GB\s*29446\s*[-—–－]", number, re.IGNORECASE):
        return title == "选煤电力消耗限额"
    return _QUOTA_TITLE.search(title) is not None
