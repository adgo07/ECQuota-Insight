"""按已保存的正式记录和试算快照生成跨企业台账。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from pydantic import ValidationError

from uebench.application.record_time import local_datetime_text, trial_datetime_text
from uebench.application.industry_benchmark import IndustrySnapshot
from uebench.domain.nx15.reporting_period import date_range


@dataclass(frozen=True)
class LedgerRow:
    kind: str
    organization: str
    period: str
    standard: str
    result: str
    recorded: str
    key: str
    trial_file: Path | None = None

    def columns(self):
        return (self.kind, self.organization, self.period, self.standard, self.result, self.recorded)


COLUMNS = ("记录类型", "企业名称", "统计期", "标准", "保存的结果", "记录时间")


def ledger_period_dates(period: str) -> tuple[date, date] | None:
    """读出台账可识别的保存统计期，兼容旧记录的年度及日期写法。"""
    normalized = "".join(period.split())
    normalized = re.sub(
        r"([0-9]{4})[年/-]([0-9]{1,2})[月/-]([0-9]{1,2})(?:日)?(?![0-9])",
        lambda value: f"{value[1]}-{int(value[2]):02d}-{int(value[3]):02d}", normalized,
    )
    normalized = re.sub(r"(?<=[0-9年月日])[-–—－到](?=[0-9]{4}(?:年|-))", "至", normalized)
    direct = _ledger_period_endpoint(normalized)
    if direct is not None:
        return direct
    delimited = re.fullmatch(r"(.+?)[至到~～—–－](.+)", normalized)
    annual_range = re.fullmatch(r"([0-9]{4}年?)-([0-9]{4}年?)", normalized)
    if endpoints := delimited or annual_range:
        start = _ledger_period_endpoint(endpoints[1])
        end = _ledger_period_endpoint(endpoints[2])
        if start is not None and end is not None and start[0] <= end[1]:
            return start[0], end[1]
    return None


def _ledger_period_endpoint(normalized: str) -> tuple[date, date] | None:
    normalized = normalized.removesuffix("全年")
    if span := date_range(normalized):
        return span
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", normalized):
        try:
            day = date.fromisoformat(normalized)
            return day, day
        except ValueError:
            return None
    return None


def ledger_period_years(period: str) -> tuple[int, int] | None:
    if span := ledger_period_dates(period):
        return span[0].year, span[1].year
    # 选煤记录可在自定义统计期之外单独保存统计年度。
    if explicit := re.fullmatch(r"([0-9]{4})年(?:\s*·\s*|\s+)(.+)", period.strip(), re.DOTALL):
        if span := ledger_period_dates(explicit[2]):
            return span[0].year, span[1].year
        year = int(explicit[1])
        if year:
            return year, year
    return None


def trial_read_error(exc: Exception) -> str:
    """对外只提示恢复办法，避免校验异常回显企业填报内容。"""
    if isinstance(exc, (ValidationError, UnicodeError, json.JSONDecodeError)):
        return "试算记录格式不兼容或内容不完整，请选择软件保存的原始试算文件。"
    if isinstance(exc, OSError):
        return "无法读写试算文件，请检查文件位置和文件夹权限。"
    return str(exc)


def _validated_trial(data: bytes):
    record = IndustrySnapshot.model_validate_json(data)
    record.require_product_scope()
    return record


def validate_archived_trial(data: bytes, path: Path) -> tuple[str, IndustrySnapshot]:
    """台账读取与迁移打包都在原文件名下核对归集标识。"""
    record = _validated_trial(data)
    identity = _trial_identity(record)
    stem = path.stem
    if ((stem.startswith("event-") and stem != f"event-{identity}")
            or (re.fullmatch(r"[0-9a-f]{64}", stem) and stem != hashlib.sha256(data).hexdigest())):
        raise ValueError("试算文件的内容与归集时的标识不一致。")
    return identity, record


def read_trial(row: LedgerRow):
    data = row.trial_file.read_bytes()
    if hashlib.sha256(data).hexdigest() != row.key:
        raise ValueError("试算文件已变化，请重新打开台账后核对。")
    return _validated_trial(data)


def _trial_identity(record: IndustrySnapshot) -> str:
    # 旧快照以完整保存内容（含时间）兼容去重。新快照还包含计算事件标识。
    # 完整内容相异的副本保留，避免把同一标识下有差异的记录静默隐藏。
    payload = record.model_dump(mode="json", exclude_unset=True)
    if record.legacy_format_version is not None:
        payload["format_version"] = payload.pop("legacy_format_version")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def trial_report_number(record: IndustrySnapshot) -> str:
    from .reporting import report_number
    return report_number(str(record.calculation_id or _trial_identity(record)), trial=True)


def _trial_row(record: IndustrySnapshot, data: bytes, path: Path) -> LedgerRow:
    digest = hashlib.sha256(data).hexdigest()
    counts = Counter(item.grade for item in record.results)
    grades = " / ".join(f"{grade} {count} 项" for grade, count in counts.items())
    return LedgerRow("试算记录", record.organization, record.period, f"{record.standard_number} {record.title}",
                     grades, trial_datetime_text(record.evaluated_at), digest, path)


def _file_signature(path: Path) -> tuple[int, ...]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class TrialArchive:
    """按文件变化更新已校验的摘要，原始快照始终保留在文件中。"""

    def __init__(self, directory: Path):
        self.directory = directory
        self._cache: dict[Path, tuple[tuple[int, ...], tuple[str, LedgerRow]]] = {}

    def _scan(self) -> tuple[dict[str, LedgerRow], list[str]]:
        entries, errors, updated = {}, [], {}
        for path in sorted(self.directory.glob("*.json")):
            try:
                signature = _file_signature(path)
                cached = self._cache.get(path)
                if cached is None or cached[0] != signature:
                    data = path.read_bytes()
                    entry = self._validated_entry(data, path)
                    if _file_signature(path) != signature:
                        raise ValueError("读取时试算文件已变化，请重新打开台账后核对。")
                    cached = signature, entry
                updated[path] = cached
                identity, row = cached[1]
                entries.setdefault(identity, row)
            except (ValueError, OSError) as exc:
                errors.append(f"{path.name}：{trial_read_error(exc)}")
        self._cache = updated
        return entries, errors

    def load(self) -> tuple[list[LedgerRow], list[str]]:
        entries, errors = self._scan()
        return list(entries.values()), errors

    def archive(self, data: bytes) -> Path:
        record = _validated_trial(data)
        entries = self._scan()[0] if record.calculation_id is None else {}
        return self._archive(record, data, entries)

    def import_files(self, paths: list[Path]) -> tuple[list[LedgerRow], list[str]]:
        entries, errors = self._scan()
        for path in paths:
            try:
                data = path.read_bytes()
                self._archive(_validated_trial(data), data, entries)
            except (ValueError, OSError) as exc:
                errors.append(f"{path.name}：{trial_read_error(exc)}")
        return list(entries.values()), errors

    @staticmethod
    def _validated_entry(data: bytes, path: Path) -> tuple[str, LedgerRow]:
        identity, record = validate_archived_trial(data, path)
        return identity, _trial_row(record, data, path)

    def _archive(self, record: IndustrySnapshot, data: bytes, entries: dict[str, LedgerRow]) -> Path:
        identity = _trial_identity(record)
        stem = f"event-{identity}" if record.calculation_id is not None else hashlib.sha256(data).hexdigest()
        target = self.directory / (stem + ".json")
        if existing := entries.get(identity):
            try:
                original = existing.trial_file
                if hashlib.sha256(original.read_bytes()).hexdigest() == existing.key:
                    return original
            except OSError:
                pass
        self.directory.mkdir(exist_ok=True, parents=True)
        if target.exists():
            entries[identity] = self._validated_entry(target.read_bytes(), target)[1]
            return target
        stream = NamedTemporaryFile(dir=self.directory, delete=False)
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(data)
            try:
                # Publish complete bytes without overwriting a concurrent import.
                if os.name == "nt":
                    temporary.rename(target)
                else:
                    os.link(temporary, target)
            except FileExistsError:
                entries[identity] = self._validated_entry(target.read_bytes(), target)[1]
            else:
                entries[identity] = _trial_row(record, data, target)
        finally:
            temporary.unlink(missing_ok=True)
        return target


def archive_trial(directory: Path, data: bytes) -> Path:
    return TrialArchive(directory).archive(data)


def load_ledger(application, archive: TrialArchive | Path):
    if isinstance(archive, Path):
        archive = TrialArchive(archive)
    rows = formal_ledger_rows(application.list_ledger_evaluations())
    trials, errors = archive.load()
    return rows + trials, errors


def formal_ledger_rows(items):
    return [
        LedgerRow("正式记录", item.organization, item.period, item.standard,
                  f"{item.status} · {item.core_result}", local_datetime_text(item.created_at), item.evaluation_id)
        for item in items
    ]
