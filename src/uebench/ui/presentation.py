"""标准库展示和既有本地时间格式入口。"""

from __future__ import annotations

from datetime import date

from .local_time import (
    DISPLAY_DATE_FORMAT,
    DISPLAY_DATETIME_FORMAT,
    DISPLAY_PLACEHOLDER,
    format_local_date,
    format_local_datetime,
    to_local,
)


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


def standard_definition_source_text(standard, origins, *, short=False) -> str:
    key = (standard.id, standard.version, standard.rule_revision)
    if key in origins:
        origin = origins[key]
        if origin is None:
            return "本机已安装，来源未登记"
        version, is_latest = origin
        label = "已安装标准包" if is_latest else "历史标准包"
        return f"{label} · {version}"
    if standard.replaced_by:
        return "旧版目录" if short else "随软件提供的旧版目录"
    return "随软件预览" if short else "随软件提供的预览定义"
