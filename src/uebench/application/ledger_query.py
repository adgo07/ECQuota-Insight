"""桌面和离线客户端共用的台账摘要检索。"""
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .management_records import LedgerRow, ledger_period_years
from .search import standard_search_text


UNKNOWN_YEAR = 0


class LedgerQuery(BaseModel):
    """本地只读查询。空年度表示全部，0 单列无法识别统计期的记录。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    query: str = ""
    kind: Literal["", "正式记录", "试算记录"] = ""
    year: int | None = Field(default=None, ge=0, le=9999)

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        return standard_search_text(value)


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    row: LedgerRow
    years: tuple[int, int] | None
    fields: tuple[str, ...]
    grades: frozenset[str]

    @classmethod
    def index(cls, row: LedgerRow):
        fields = tuple(standard_search_text(value) for value in (row.organization, row.standard, row.result))
        # 摘要可能含“未达3级”或“超出3级”，不能按子串计入达标的第 3 级。
        grades = frozenset(re.findall(r"(?:^|[·/]\s*)([123]级)(?=\s|$)", fields[-1]))
        return cls(row, ledger_period_years(row.period), fields, grades)

    def matches(self, criteria: LedgerQuery) -> bool:
        if criteria.kind and self.row.kind != criteria.kind:
            return False
        if criteria.year is not None:
            start, end = self.years or (UNKNOWN_YEAR, UNKNOWN_YEAR)
            if not start <= criteria.year <= end:
                return False
        if criteria.query in {"1级", "2级", "3级"}:
            return criteria.query in self.grades
        return not criteria.query or any(criteria.query in value for value in self.fields)


def ledger_page(entries: list[LedgerEntry], criteria: LedgerQuery, *, offset: int = 0, limit: int = 20) -> dict:
    """供离线客户端分页读取同一批已校验摘要，不传递试算文件路径和原始输入。"""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("起始位置须为非负整数，每页可读取 1 至 100 条。")
    items = []
    total = 0
    for entry in entries:
        if not entry.matches(criteria):
            continue
        if offset <= total < offset + limit:
            row = entry.row
            items.append(dict(key=row.key, kind=row.kind, organization=row.organization, period=row.period,
                              standard=row.standard, result=row.result, recorded=row.recorded))
        total += 1
    return {"total": total, "offset": offset, "items": items}
