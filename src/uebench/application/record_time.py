"""以操作系统本地时间展示存档，原始时间戳仍保留在快照中。"""
from datetime import datetime, timezone


DISPLAY_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def to_local(dt: datetime) -> datetime:
    """正式库无时区值按 UTC 读取，带偏移量的时间按原偏移量转换。"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def local_datetime_text(value: datetime) -> str:
    return to_local(value).strftime(DISPLAY_DATETIME_FORMAT)


def trial_datetime_text(original: str) -> str:
    """旧试算可能只有日期或自定义文本，缺失时区时不推测。"""
    try:
        value = datetime.fromisoformat(original)
        return original if value.tzinfo is None else local_datetime_text(value)
    except (ValueError, OverflowError, OSError):
        return original
