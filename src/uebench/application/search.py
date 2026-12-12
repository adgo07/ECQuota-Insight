"""管理人员复制标准号时常见的排版差异，仅用于检索。"""
import re
from unicodedata import normalize


def standard_search_text(value: str) -> str:
    value = normalize("NFKC", value).casefold().strip()
    value = re.sub(r"\bgb\s+(?=\d)", "gb", value)
    return re.sub(r"(?<=\d)\s*[-‐‑‒–—―−]\s*(?=\d)", "-", value)
