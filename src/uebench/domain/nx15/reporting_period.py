"""Parse recognizable reporting periods for standard applicability notes."""

import re
from calendar import monthrange
from datetime import date


_NAMED_PERIOD = re.compile(
    r"([0-9]{4})(?:年度?|年?(?:第?([1-4一二三四])季度|([上下])半年))?"
)
_MONTH = re.compile(r"([0-9]{4})(?:-([0-9]{2})|年([0-9]{1,2})月)")
_DATE_RANGE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\s*[至~～]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})")


def date_range(period: str) -> tuple[date, date] | None:
    """Return dates inclusive of both endpoints when the text identifies a period."""
    period = period.strip()
    named = _NAMED_PERIOD.fullmatch(period)
    explicit = _DATE_RANGE.fullmatch(period)
    try:
        if named:
            year, quarter, half = named.groups()
            year = int(year)
            if quarter:
                quarter_number = "一二三四".index(quarter) + 1 if quarter in "一二三四" else int(quarter)
                end_month = quarter_number * 3
                start_month = end_month - 2
            elif half:
                start_month, end_month = (1, 6) if half == "上" else (7, 12)
            else:
                start_month, end_month = 1, 12
            return date(year, start_month, 1), date(year, end_month, monthrange(year, end_month)[1])
        month_match = _MONTH.fullmatch(period)
        if month_match:
            year = int(month_match[1])
            month = int(month_match[2] or month_match[3])
            return date(year, month, 1), date(year, month, monthrange(year, month)[1])
        if explicit:
            start, end = map(date.fromisoformat, explicit.groups())
            if start <= end:
                return start, end
    except ValueError:
        return None
    return None


def full_month_count(start: date, end: date) -> int | None:
    if start.day != 1 or end.day != monthrange(end.year, end.month)[1]:
        return None
    return 12 * (end.year - start.year) + end.month - start.month + 1


def covers_year(start: date, end: date) -> bool:
    if start.year == date.max.year:
        return start == date(start.year, 1, 1) and end == date.max
    try:
        anniversary = start.replace(year=start.year + 1)
    except ValueError:  # 2月29日的完整年度覆盖翌年2月末。
        anniversary = date(start.year + 1, 3, 1)
    return end.toordinal() + 1 >= anniversary.toordinal()
