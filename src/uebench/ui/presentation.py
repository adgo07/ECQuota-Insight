"""UTC to operating-system local time helpers for user-facing display.

Reported defect (ECQ-RS05): the evaluation-record list rendered
``2026-10-04 15:31:39.338366`` while the operator's Windows clock read
``2026-10-04 23:31:39``.  The stored value was correct UTC; the UI printed the
raw column value, in UTC, with microseconds.

Contract:

* storage stays UTC -- no schema change and no rewriting of historical rows;
* the conversion happens here, in the presentation layer only;
* ordinary user-visible output is ``YYYY-MM-DD HH:MM:SS``: to the second, never
  with microseconds;
* a naive ``datetime`` read back from storage is UTC.  It is **never** treated as
  already-local, which is what produced the double-``+8`` class of bug.
  :func:`to_local` attaches ``timezone.utc`` to a naive value and only then
  converts, and an already-aware value is converted as-is -- so the two entry
  forms of the same instant agree exactly.

This module is UI-adjacent but must import without Qt: formatting a timestamp
needs no QApplication, and non-widget code paths need the same helpers.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Final

__all__ = [
    "DISPLAY_DATE_FORMAT",
    "DISPLAY_DATETIME_FORMAT",
    "DISPLAY_PLACEHOLDER",
    "format_local_date",
    "format_local_datetime",
    "software_support_text",
    "standard_status_text",
    "to_local",
]


#: Shown instead of a timestamp that does not exist (for example ``None``).
DISPLAY_PLACEHOLDER: Final[str] = "—"

#: Ordinary user-facing formats.  Seconds precision, no microseconds.
DISPLAY_DATETIME_FORMAT: Final[str] = "%Y-%m-%d %H:%M:%S"
DISPLAY_DATE_FORMAT: Final[str] = "%Y-%m-%d"


def standard_status_text(standard, on_date: date) -> str:
    """依据已登记的标准题录和日期显示效力，规则草稿仍可对应已发布标准。"""
    from uebench.application.official_sources import official_source_url
    from uebench.domain.models import LifecycleStatus, PublicationStatus

    if on_date < standard.publication_date:
        return "待确认"
    if standard.publication_status is not PublicationStatus.PUBLISHED and not official_source_url(standard):
        return "待确认"
    if standard.obsolete_date is not None:
        ended = on_date >= standard.obsolete_date
    else:
        ended = standard.lifecycle_status is LifecycleStatus.OBSOLETE
    if ended:
        return "已替代" if standard.replaced_by else "已废止"
    if on_date < standard.effective_date:
        return "尚未实施"
    return "当前有效"


def software_support_text(standard) -> str:
    """只投影已批准正式范围；存在旧 Rule 不代表接入已验收。"""
    from uebench.application.evaluation_support import (
        evaluation_support_label, FORMAL_EVALUATION_SUPPORTED_LABEL,
        FORMAL_EVALUATION_UNSUPPORTED_LABEL, supports_formal_evaluation,
    )
    from .standard_ui import standard_adapter
    label = evaluation_support_label(standard)
    if label == FORMAL_EVALUATION_UNSUPPORTED_LABEL:
        standard_id = getattr(standard, "id", standard)
        adapter = standard_adapter(standard_id)
        if adapter and adapter.trial_dialog is not None:
            return "可试算" if supports_formal_evaluation(standard_id) else "指标试算"
    return {FORMAL_EVALUATION_SUPPORTED_LABEL:"正式评价",
            FORMAL_EVALUATION_UNSUPPORTED_LABEL:"未开放"}.get(label, label)


def standard_definition_source_text(standard, origins, *, short: bool = False) -> str:
    key = (standard.id, standard.version, standard.rule_revision)
    if key in origins:
        origin = origins[key]
        if origin is None:
            return "本机安装" if short else "本机已安装，来源未登记"
        version, is_latest = origin
        label = "已安装签包" if is_latest else "既往签包"
        return label if short else f"{label} · {version}"
    if standard.replaced_by:
        return "旧版目录" if short else "随软件提供的旧版目录"
    return "随软件预览" if short else "随软件提供的预览定义"


def to_local(dt: datetime) -> datetime:
    """Return ``dt`` as an aware datetime in the operating-system local zone.

    A naive ``dt`` is interpreted as UTC (that is what the database stores) and a
    ``dt`` that already carries a ``tzinfo`` is converted from that zone.  Either
    way the returned value represents the same instant and is aware, so callers
    can never accidentally add the local offset a second time.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def format_local_datetime(dt: datetime | None) -> str:
    """Format ``dt`` as local ``YYYY-MM-DD HH:MM:SS``; placeholder when ``None``."""
    if dt is None:
        return DISPLAY_PLACEHOLDER
    return to_local(dt).strftime(DISPLAY_DATETIME_FORMAT)


def format_local_date(value: date | datetime | None) -> str:
    """Format a date-only field as local ``YYYY-MM-DD``; placeholder when ``None``.

    A ``datetime`` is converted to local time first, so a UTC instant late in the
    day does not display the previous local date.
    """
    if value is None:
        return DISPLAY_PLACEHOLDER
    if isinstance(value, datetime):
        return to_local(value).strftime(DISPLAY_DATE_FORMAT)
    return value.strftime(DISPLAY_DATE_FORMAT)
