"""单位产品能耗限额的应用范围。旧包和历史快照仍可按原身份读取。"""

import re
from unicodedata import normalize

from uebench.domain.models import CEMENT_STANDARD_ID, StandardDefinition
from uebench.domain.nx15.registry import STANDARDS as TRIAL_STANDARD_IDS


OUTSIDE_SCOPE_MESSAGE = "该标准不属于单位产品能耗限额软件的适用范围。"
# 只依据软件登记的版本开放独立入口。引用其他标准不增加可评价对象。
FORMAL_STANDARD_IDS = frozenset({"gb-29446-2019", "gb-21342-2025", CEMENT_STANDARD_ID})
CATALOGUE_IDS = FORMAL_STANDARD_IDS | TRIAL_STANDARD_IDS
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
    """仅允许目录内的强制性国标。定义还须核对标准号、版本和名称。"""
    if isinstance(standard, str):
        return standard in CATALOGUE_IDS
    number = _standard_number(standard.number)
    title = _standard_title(standard.title)
    if (
        standard.id not in CATALOGUE_IDS or number is None or number["recommended"]
        or standard.id != _national_standard_id(number) or _has_excluded_title(title)
    ):
        return False
    if number["number"] == "29446":
        return title == "选煤电力消耗限额"
    return _QUOTA_TITLE.search(title) is not None


def is_trial_identity_in_product_scope(standard_id: str, number: str, title: str, *, legacy_title: bool) -> bool:
    """核对已登记试算版本的快照标识，兼容旧版快照保存的产品简称。"""
    match = _standard_number(number)
    title = _standard_title(title)
    return (
        standard_id in CATALOGUE_IDS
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
