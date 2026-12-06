"""单位产品能耗限额的应用范围。旧包和历史快照仍可按原身份读取。"""

import re
from unicodedata import normalize

from uebench.domain.models import StandardDefinition


OUTSIDE_SCOPE_MESSAGE = "该标准不属于单位产品能耗限额软件的适用范围。"
_EXCLUDED_IDS = frozenset({"gb-47834-2026"})
_NATIONAL_STANDARD = re.compile(
    r"GB(?P<recommended>/T)?\s*(?P<number>\d+(?:\.\d+)?)\s*[-—–－]\s*(?P<year>\d{4})",
    re.IGNORECASE,
)
_QUOTA_TITLE = re.compile(r"单位产品(?:能源消耗|能耗|电力消耗|电能消耗|电耗)限额$")
_EXCLUDED_TITLE_TERMS = ("能效限定", "能效等级", "能源效率", "设备能效", "碳排放", "温室气体", "碳足迹")
_LEGACY_TRIAL_TITLES = frozenset({("gb-36888-2018", "预拌混凝土")})


def standard_id_of(value: object) -> str | None:
    """从标准 ID 或带有字符串 ID 的对象取得标准标识。"""
    if isinstance(value, str):
        return value
    candidate = getattr(value, "id", None)
    return candidate if isinstance(candidate, str) else None


def is_in_product_scope(standard: StandardDefinition | str) -> bool:
    """已知排除项可按 ID 提前识别，实际定义还需检查标准名称。"""
    if isinstance(standard, str):
        return standard not in _EXCLUDED_IDS
    number = _standard_number(standard.number)
    title = _standard_title(standard.title)
    if (
        standard.id in _EXCLUDED_IDS or number is None
        or _national_standard_id(number) in _EXCLUDED_IDS or _has_excluded_title(title)
    ):
        return False
    if number["number"] == "29446" and not number["recommended"]:
        return title == "选煤电力消耗限额"
    return _QUOTA_TITLE.search(title) is not None


def is_trial_identity_in_product_scope(standard_id: str, number: str, title: str, *, legacy_title: bool) -> bool:
    """核对已登记试算版本的快照标识，兼容旧版快照保存的产品简称。"""
    match = _standard_number(number)
    title = _standard_title(title)
    return (
        standard_id not in _EXCLUDED_IDS
        and match is not None
        and not match["recommended"]
        and standard_id == _national_standard_id(match)
        and not _has_excluded_title(title)
        and (_QUOTA_TITLE.search(title) is not None or (legacy_title and (standard_id, title) in _LEGACY_TRIAL_TITLES))
    )


def _standard_number(number: str) -> re.Match[str] | None:
    return _NATIONAL_STANDARD.fullmatch(normalize("NFKC", number).strip())


def _national_standard_id(number: re.Match[str]) -> str:
    return f"gb-{number['number']}-{number['year']}"


def _standard_title(title: str) -> str:
    return "".join(normalize("NFKC", title).split())


def _has_excluded_title(title: str) -> bool:
    return any(term in title for term in _EXCLUDED_TITLE_TERMS)
