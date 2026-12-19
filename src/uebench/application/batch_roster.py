"""企业批次任务。保存办理身份、可选原始输入与结果引用，业务结果仍由原评价服务生成。"""
from __future__ import annotations

import csv
import io
import os
import re
import sys
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Literal, TypeGuard
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .batch_inputs import NUMERIC_HEADERS, RosterCell, read_form_inputs

if TYPE_CHECKING:
    from .management_records import LedgerRow


RosterSheet = tuple[str, Iterable[tuple[RosterCell, ...]]]
RosterWorkbookReader = Callable[[Path], AbstractContextManager[Iterable[RosterSheet]]]


class RosterImportError(ValueError):
    """无法读取导入名单。"""


def record_matches_organization(record: LedgerRow | None, organization: str) -> TypeGuard[LedgerRow]:
    return (
        record is not None
        and record.organization.strip() == organization
        and not record.result.startswith("记录损坏")
    )


class BatchTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str = Field(default_factory=lambda: uuid4().hex)
    organization: str
    year: str
    period: str
    product: str = ""
    standard_hint: str = ""
    standard_id: str = ""
    form_inputs: dict[str, str] = Field(default_factory=dict)
    imported_standard: str | None = None
    state: Literal["未开始", "进行中", "缺项", "已完成"] = "未开始"
    reason: str = ""
    record_kind: str = ""
    record_key: str = ""
    result: str = ""

    def identity(self, *, imported=False):
        key = self.standard_id or self.standard_hint
        if imported and self.imported_standard is not None:
            key = self.imported_standard
        return (self.organization, key, self.product, self.year, self.period)


class BatchData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    name: str = "企业能耗对标"
    year: str = Field(default_factory=lambda: str(date.today().year))
    period: str = "全年"
    imported_at: str = ""
    rows: list[BatchTask] = Field(default_factory=list)


@dataclass
class ImportFeedback:
    added: int = 0
    duplicates: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    trimmed: list[str] = field(default_factory=list)
    ignored_sheets: list[str] = field(default_factory=list)

    accepted_inputs: list[str] = field(default_factory=list)
    skipped_inputs: list[str] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)

    def summary(self):
        parts = [f"新增 {self.added} 项"]
        if self.accepted_inputs:
            parts.append(f"预填 {len(self.accepted_inputs)} 格")
        if self.duplicates:
            parts.append(f"重复 {len(self.duplicates)} 行")
        if self.invalid:
            parts.append(f"需修正 {len(self.invalid)} 行")
        if self.skipped_inputs:
            parts.append(f"{len(self.skipped_inputs)} 格业务数值待核对")
        summary = "，".join(parts) + "。"
        if self.skipped_inputs:
            summary += "请查看导入明细，缺少的业务数值可在办理时补录。"
        return summary

    def details(self):
        parts = []
        for title, items in (("重复", self.duplicates), ("异常", self.invalid), ("去除首尾空格", self.trimmed),
                             ("已预填字段", self.accepted_inputs), ("跳过的字段", self.skipped_inputs),
                             ("忽略的列", self.ignored_columns), ("未含名单表头的工作表", self.ignored_sheets)):
            if items:
                parts.append(f"{title}（{len(items)}）\n" + "\n".join(items))
        return "\n\n".join(parts)


_HEADERS = {
    "企业名称": "organization", "企业": "organization", "单位名称": "organization",
    "适用标准": "standard_hint", "标准": "standard_hint", "标准编号": "standard_hint", "标准号": "standard_hint",
    "主要产品": "product", "产品名称": "product", "产品": "product", "产品或工序": "product",
    "所属行业": "industry", "行业": "industry",
    "统计年度": "year", "统计年份": "year", "年度": "year", "年份": "year",
    "统计期": "period", "统计期间": "period", "期间": "period", "核算周期": "period",
}


def _csv_rows(text, *, delimiter=","):
    try:
        yield from csv.reader(io.StringIO(text), delimiter=delimiter)
    except csv.Error as exc:
        raise RosterImportError("无法读取企业名单，请检查分列格式及单元格长度。") from exc


def _read_csv_text(path: Path) -> str:
    try:
        return path.read_text("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return path.read_text("gb18030")
        except UnicodeDecodeError as exc:
            raise RosterImportError("无法识别 CSV 名单编码，请另存为 UTF-8 后重试。") from exc


def _number_key(value):
    return re.sub(r"[\s_—–-]", "", str(value)).upper()


def resolve_standard(hint, product, industry, standards):
    if hint:
        target = _number_key(hint)
        matches = [s.id for s in standards if target in (_number_key(s.id), _number_key(s.number),
                   _number_key(s.title), _number_key(s.number + s.title))]
        return matches[0] if len(matches) == 1 else ""
    for keyword in (product, industry):
        if not keyword:
            continue
        exact = [s.id for s in standards if any(p.name == keyword for p in s.products)]
        if len(exact) == 1:
            return exact[0]
        named = [s.id for s in standards if s.title.startswith(keyword + "单位产品")]
        if len(named) == 1:
            return named[0]
        matches = [s.id for s in standards if keyword in s.title or any(p.name.startswith(keyword) for p in s.products)]
        if len(matches) == 1:
            return matches[0]
    return ""


def _column_map(cells, info):
    values = (cell.value if isinstance(cell, RosterCell) else cell for cell in cells)
    names = [str(value).strip() if value is not None else "" for value in values]
    mapping = {ix: _HEADERS.get(name, name) for ix, name in enumerate(names) if name in _HEADERS or name in NUMERIC_HEADERS}
    if "organization" in mapping.values():
        for ix, name in enumerate(names):
            if name and ix not in mapping and name not in info.ignored_columns:
                info.ignored_columns.append(name)
    return mapping


def _table_rows(rows, info, *, sheet="", allow_plain=False):
    """工作簿可在表头前含封面和说明。只读取可识别列，保留源行号。"""
    iterator = enumerate(rows, start=1)
    headers = {}
    pending = []
    for number, row in iterator:
        mapping = _column_map(row, info)
        if "organization" in mapping.values():
            if len(mapping) != len(set(mapping.values())):
                raise ValueError(f"{sheet} 第 {number} 行存在重复的名单列，请核对表头。")
            headers = mapping
            break
        if allow_plain:
            pending.append((number, row))
    if not headers:
        if not allow_plain:
            info.ignored_sheets.append(sheet or "当前表格")
            return
        for number, row in pending:
            pos = f"第 {number} 行"
            if len(row) > 1:
                info.invalid.append(f"{pos}（多列粘贴请包含“企业名称”表头）")
            else:
                yield pos, {"organization": row[0] if row else ""}
        return
    for number, row in iterator:
        pos = (sheet + " " if sheet else "") + f"第 {number} 行"
        yield pos, {key: row[ix] if ix < len(row) else "" for ix, key in headers.items()}


def _identity_fields(values, pos, info):
    result = {}
    for key, cell in values.items():
        if key in NUMERIC_HEADERS:
            continue
        if isinstance(cell, RosterCell):
            if cell.kind in {"formula", "error"}:
                raise ValueError("名单字段含公式或错误单元格")
            cell = cell.value
        if key != "year" and cell is not None and not isinstance(cell, str):
            raise ValueError("企业、产品、标准和期间须为文本")
        raw = "" if cell is None else str(cell)
        result[key] = raw.strip()
        if raw != raw.strip() and pos not in info.trimmed:
            info.trimmed.append(pos)
    if not result.get("organization"):
        raise ValueError("企业名称为空")
    return result


def _period_fields(year, period, default_year, default_period):
    if year:
        match = re.fullmatch(r"([0-9]{4})(?:年|年度)?", year)
        if not match or int(match[1]) == 0:
            raise ValueError("统计年度须为四位年份")
        year = match[1]
    if period:
        match = re.fullmatch(r"([0-9]{4})(?:年(?:度)?|[-/])?\s*(全年|[0-9]{1,2}月?)?", period)
        if match:
            if year and year != match[1]:
                raise ValueError("统计年度与统计期不一致")
            year = match[1]
            part = match[2] or "全年"
            if part != "全年":
                month = int(part.rstrip("月"))
                if not 1 <= month <= 12:
                    raise ValueError("统计期月份须为 1～12")
                part = f"{month}月"
            period = part
        else:
            # 自定义期间保留原始文本；没有单列年度时可从起始年继承。
            starts = re.match(r"^([0-9]{4})(?=[年/-])", period)
            if starts:
                if year and year != starts[1]:
                    raise ValueError("统计年度与统计期不一致")
                year = starts[1]
    if year == "0000":
        raise ValueError("统计年度须为有效年份")
    return year or default_year, period or default_period


class BatchRoster:
    def __init__(self, path: Path, *, workbook_reader: RosterWorkbookReader | None = None):
        self.path = Path(path)
        self._workbook_reader = workbook_reader
        self.reload()

    def reload(self):
        latest = self.path.read_bytes() if self.path.exists() else None
        try:
            data = BatchData.model_validate_json(latest) if latest is not None else BatchData()
        except ValidationError as exc:
            raise ValueError("批次名单文件无法读取，请核对数据目录中的名单文件。") from exc
        self._base, self._data = latest, data

    @property
    def rows(self):
        return list(self._data.rows)

    @property
    def name(self):
        return self._data.name

    @property
    def year(self):
        return self._data.year

    @property
    def period(self):
        return self._data.period

    @property
    def imported_at(self):
        return self._data.imported_at

    def _write(self, **changes):
        updated = self._data.model_copy(update=changes)
        content = updated.model_dump_json(indent=2).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        # 锁的生命周期是打开的句柄；退出或进程崩溃后均由 OS 释放。
        with lock.open("a+b") as handle:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError("其他窗口正在保存批次，请稍后重试。") from exc
            latest = self.path.read_bytes() if self.path.exists() else None
            if latest != self._base:
                self.reload()
                raise ValueError("其他窗口已更新批次，已重新载入；请核对后重试。")
            tmp = None
            try:
                with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                    tmp = Path(stream.name)
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.path)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
        self._data = updated
        self._base = content

    def configure(self, name, year, period):
        if not name.strip() or not period.strip() or not re.fullmatch(r"[1-9][0-9]{3}", year):
            raise ValueError("请填写批次名称、四位年度和期间。")
        self._write(name=name.strip(), year=year, period=period.strip())

    def clear(self):
        self._write(**BatchData().model_dump())

    def get(self, task_id):
        for row in self.rows:
            if row.id == task_id:
                return row
        raise ValueError("任务已移除，请刷新名单。")

    def _update(self, row: BatchTask, **changes):
        updated = row.model_copy(update=changes)
        self._write(rows=[updated if item.id == row.id else item for item in self.rows])
        return updated

    def reconcile_records(self, records):
        """核实整个资料库内的已绑定记录。保留失效引用，原记录恢复后可再次辨认。"""
        lookup = {(row.kind, row.key): row for row in records}
        rows = self.rows
        changed = False
        for i, task in enumerate(rows):
            if not task.record_key:
                continue
            record = lookup.get((task.record_kind, task.record_key))
            if record_matches_organization(record, task.organization):
                state, reason, result = "已完成", "", task.result or record.result
            else:
                state, reason, result = "缺项", "原记录已移除或无法核验，请恢复原记录或重新办理", ""
            if (task.state, task.reason, task.result) != (state, reason, result):
                rows[i] = task.model_copy(update={"state": state, "reason": reason, "result": result})
                changed = True
        if changed:
            self._write(rows=rows)

    def choose_standard(self, task_id, standard_id):
        row = self.get(task_id)
        if row.state == "已完成" or not standard_id:
            raise ValueError("已完成任务的标准不能改动。")
        return self._restart(row, standard_id, "未开始")

    def start(self, task_id, standard_id):
        row = self.get(task_id)
        if row.state == "已完成" or not standard_id:
            raise ValueError("请选择未完成的任务和适用标准。")
        return self._restart(row, standard_id, "进行中")

    def _restart(self, row, standard_id, state):
        return self._update(row, standard_id=standard_id, state=state, reason="", record_key="", record_kind="", result="")

    def missing(self, task_id, reason):
        row = self.get(task_id)
        if row.state == "已完成":
            raise ValueError("已绑定结果的任务不能改为缺项。")
        return self._update(row, state="缺项", reason=reason or "请补全评价资料")

    def complete(self, task_id, record_kind, record_key, result):
        row = self.get(task_id)
        if row.state == "已完成" and (row.record_kind, row.record_key) == (record_kind, record_key):
            return row
        if not record_key or record_kind not in {"正式记录", "试算记录"}:
            raise ValueError("未取得已保存的正式或试算记录。")
        if row.record_key or any((r.record_kind, r.record_key) == (record_kind, record_key) for r in self.rows):
            raise ValueError("此任务或记录已绑定，请检查批次。")
        return self._update(row, state="已完成", reason="", record_kind=record_kind,
                            record_key=record_key, result=result)

    def _add(self, source, info, standards, *, from_file=False):
        rows = self.rows
        known = {identity for row in rows for identity in (row.identity(), row.identity(imported=True))}
        added = []
        for pos, raw in source:
            try:
                values = _identity_fields(raw, pos, info)
                year, period = _period_fields(values.get("year", ""), values.get("period", ""), self.year, self.period)
                hint, product = values.get("standard_hint", ""), values.get("product", "")
                standard_id = resolve_standard(hint, product, values.get("industry", ""), standards)
                row = BatchTask(organization=values["organization"], year=year, period=period,
                                product=product, standard_hint=hint, standard_id=standard_id, imported_standard=standard_id or hint)
            except ValueError as exc:
                info.invalid.append(f"{pos}（{exc}）")
                continue
            if row.identity() in known:
                info.duplicates.append(pos)
            else:
                known.add(row.identity())
                inputs = read_form_inputs(raw, standard_id, pos, info, from_file=from_file)
                added.append(row.model_copy(update={"form_inputs": inputs}))
        if not added and not (info.duplicates or info.invalid) and info.ignored_sheets:
            raise ValueError("未找到带有企业数据的名单表。请使用“企业名称”作为表头，在下方录入企业。")
        if added:
            info.added = len(added)
            changes = {}
            if not rows:
                for key in ("year", "period"):
                    vals = {getattr(row, key) for row in added}
                    if len(vals) == 1:
                        changes[key] = vals.pop()
            self._write(rows=rows + added, imported_at=datetime.now(timezone.utc).isoformat(), **changes)
        return info

    def import_text(self, text, standards):
        info = ImportFeedback()
        rows = _csv_rows(text, delimiter="\t")
        return self._add(_table_rows(rows, info, allow_plain=True), info, standards)

    def import_file(self, path, standards):
        path = Path(path)
        info = ImportFeedback()
        if path.suffix.lower() == ".csv":
            rows = _csv_rows(_read_csv_text(path))
            return self._add(_table_rows(rows, info, sheet=path.name), info, standards, from_file=True)
        if path.suffix.lower() != ".xlsx":
            raise ValueError("请选择 .xlsx 或 .csv 名单。")
        if self._workbook_reader is None:
            raise RosterImportError("当前未配置 Excel 名单读取功能。可以另存为 CSV 后导入。")
        with self._workbook_reader(path) as sheets:
            entries = (entry for title, rows in sheets for entry in _table_rows(rows, info, sheet=title))
            return self._add(entries, info, standards, from_file=True)
