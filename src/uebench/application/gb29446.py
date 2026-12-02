"""GB 29446 application-layer mapping shared by the desktop UI and Excel adapter.

This module is UI-neutral and adapter-neutral.  It holds the mapping rules that
both the GUI and the Excel adapter must agree on, so that a workbook and a
manually filled form produce the same canonical ``EvaluationRequest``:

* the accounting-period vocabulary and its ``notes`` codec;
* the user-facing field vocabulary for the reference standard.

It must not import PySide6, openpyxl, SQLAlchemy, the infrastructure layer or the
UI layer. The accounting-period codec preserves legacy notes and accepts an
explicit statistics year from the desktop form.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Adapter identity (machine-readable; never shown to end users)
# ---------------------------------------------------------------------------

GB29446_STANDARD_ID = "gb-29446-2019"

GB29446_EXCEL_ADAPTER_ID = "ecq.gb29446.excel.v1"
GB29446_EXCEL_TEMPLATE_VERSION = "1.0"

# ---------------------------------------------------------------------------
# Accounting period
# ---------------------------------------------------------------------------

PERIOD_FULL_YEAR = "全年"
PERIOD_CUSTOM = "自定义"

#: Options offered to users.  Order is user-visible and stable.
GB29446_PERIOD_OPTIONS: tuple[str, ...] = (
    PERIOD_FULL_YEAR,
    *(f"{month}月" for month in range(1, 13)),
    PERIOD_CUSTOM,
)

#: Historical period label that predates the current option list.  Records saved
#: before the vocabulary was normalised used ``1月～12月`` for a full year.  The
#: decoder must keep mapping it to ``全年`` so historical notes continue to
#: decode exactly as they did before this codec was extracted.
_LEGACY_FULL_YEAR_LABEL = "1月～12月"

_PERIOD_PREFIX = "核算周期："
_CUSTOM_PREFIX = "自定义周期："
_NOTE_PREFIX = "备注："
_YEAR_PREFIX = "统计年度："
_EXPLICIT_YEAR = re.compile(
    r"(?<![0-9])([0-9]{4})(?=\s*(?:年|[-–—~～至]\s*[0-9]{4}\s*年)|[-/][0-9]{1,2}(?![0-9]))"
)

# ---------------------------------------------------------------------------
# User-facing field vocabulary
# ---------------------------------------------------------------------------

#: Sheet/field labels used by the GB29446 template.  These are display labels,
#: not the canonical ``input key`` values used by the domain.
FIELD_ORGANIZATION_NAME = "企业名称"
FIELD_EVALUATION_DATE = "评价日期"
FIELD_PERIOD = "核算周期"
FIELD_CUSTOM_PERIOD = "自定义周期"
FIELD_COAL_TYPE = "煤种"
FIELD_WASHING_PROCESS = "选煤工艺"
FIELD_ELECTRICITY = "统计期选煤电力消耗量 E_d"
FIELD_RAW_COAL = "统计期入选原煤量 m"
FIELD_NOTES = "备注"

#: Canonical domain input keys for the detail-mode calculation.  The Excel
#: adapter maps user fields onto these keys; it never computes ``k``, ``e_d``
#: or a grade itself.
INPUT_WASHING_PROCESS = "washing_process"
INPUT_ELECTRICITY = "electricity_consumption"
INPUT_RAW_COAL = "raw_coal_input"

UNIT_ELECTRICITY = "kW·h"
UNIT_RAW_COAL = "t"

#: The workbook carries exactly one evaluation, so these are fixed.
EXCEL_SELECTION_MODE_VALUE = "CURRENT"


def valid_period_year(value: str) -> bool:
    return len(value) == 4 and value.isascii() and value.isdecimal() and int(value) > 0


def encode_period_notes(period: str, custom_period: str, note: str, *, year: str = "") -> str:
    """Encode accounting-period fields into the persisted ``notes`` text.

    The workbook adapter uses the existing encoding. Desktop forms can supply
    the statistics year as an additional line in the saved metadata.
    """
    lines = [f"{_PERIOD_PREFIX}{period}"]
    if period == PERIOD_CUSTOM:
        lines.append(f"{_CUSTOM_PREFIX}{custom_period.strip()}")
    if year:
        if not valid_period_year(year):
            raise ValueError("请填写四位统计年度。")
        if period == PERIOD_CUSTOM:
            custom = custom_period.strip()
            stated_years = {custom} if valid_period_year(custom) else set(_EXPLICIT_YEAR.findall(custom))
            if len(stated_years) == 1 and year not in stated_years:
                raise ValueError("自定义统计期中的年份与统计年度不一致。")
        lines.append(f"{_YEAR_PREFIX}{year}")
    if note.strip():
        lines.append(f"{_NOTE_PREFIX}{note.strip()}")
    return "\n".join(lines)


def _decode_period_notes(notes: str | None) -> tuple[str, str, str, str, bool]:
    """Decode persisted ``notes`` back into ``(period, custom_period, note)``.

    Historical compatibility (must be preserved exactly):

    * a missing or unrecognised first line yields ``("全年", "", notes)``;
    * the legacy full-year label ``1月～12月`` maps to ``全年``;
    * a period outside :data:`GB29446_PERIOD_OPTIONS` falls back to ``全年``
      and the original notes text is returned unchanged as the note;
    * ``自定义周期：`` is only consumed when the period is ``自定义``.
    """
    lines = (notes or "").splitlines()
    if not lines or not lines[0].startswith(_PERIOD_PREFIX):
        return PERIOD_FULL_YEAR, "", notes or "", "", False
    period = lines[0].split("：", 1)[1].strip()
    if period == _LEGACY_FULL_YEAR_LABEL:
        period = PERIOD_FULL_YEAR
    if period not in GB29446_PERIOD_OPTIONS:
        return PERIOD_FULL_YEAR, "", notes or "", "", False
    custom_period = ""
    remaining = lines[1:]
    if period == PERIOD_CUSTOM and remaining and remaining[0].startswith(_CUSTOM_PREFIX):
        custom_period = remaining.pop(0).split("：", 1)[1].strip()
    year = ""
    if remaining and remaining[0].startswith(_YEAR_PREFIX):
        candidate = remaining[0].removeprefix(_YEAR_PREFIX)
        if valid_period_year(candidate):
            year = candidate
            remaining.pop(0)
    note = "\n".join(remaining)
    if note.startswith(_NOTE_PREFIX):
        note = note.split("：", 1)[1]
    return period, custom_period, note, year, True


def decode_period_notes(notes: str | None) -> tuple[str, str, str]:
    period, custom, note, _year, _recognized = _decode_period_notes(notes)
    return period, custom, note


def period_year(notes: str | None) -> str:
    return _decode_period_notes(notes)[3]


def recorded_period(notes: str | None, *, allow_free_text: bool = False) -> str:
    period, custom, _note, year, recognized = _decode_period_notes(notes)
    if not recognized:
        return ((notes or "").strip() if allow_free_text else "") or "未记录"
    value = custom if period == PERIOD_CUSTOM else period
    if not value:
        return "未记录"
    first_year = _EXPLICIT_YEAR.search(value)
    if not year or value == year or (first_year and first_year.start() == 0 and first_year[1] == year):
        return value
    separator = " · " if first_year else " "
    return f"{year}年{separator}{value}"
