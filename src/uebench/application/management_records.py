"""按已保存的正式记录和试算快照生成跨企业台账。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

from uebench.application.industry_benchmark import IndustrySnapshot


@dataclass(frozen=True)
class LedgerRow:
    kind: str
    organization: str
    period: str
    standard: str
    result: str
    recorded: str
    key: str

    def columns(self):
        return (self.kind, self.organization, self.period, self.standard, self.result, self.recorded)


COLUMNS = ("记录类型", "企业名称", "统计期", "标准", "保存的结果", "记录时间")


def read_trial(path: Path):
    record = IndustrySnapshot.model_validate_json(path.read_bytes())
    record.require_product_scope()
    return record


def archive_trial(directory: Path, data: bytes) -> Path:
    record = IndustrySnapshot.model_validate_json(data)
    record.require_product_scope()
    directory.mkdir(exist_ok=True, parents=True)
    target = directory / (hashlib.sha256(data).hexdigest() + ".json")
    if target.is_file() and target.read_bytes() == data:
        return target
    stream = NamedTemporaryFile(dir=directory, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def load_ledger(application, directory):
    rows, errors = [], []
    page = 1
    while True:
        batch = application.query_evaluations(page=page, page_size=100)
        for item in batch.items:
            rows.append(LedgerRow("正式记录", item.organization, item.period, item.standard,
                                  f"{item.status} · {item.core_result}", item.created_at.isoformat(), item.evaluation_id))
        if not batch.items or batch.page * batch.page_size >= batch.total:
            break
        page += 1
    for path in sorted(directory.glob("*.json")):
        try:
            record = read_trial(path)
        except (ValueError, OSError) as exc:
            errors.append(f"{path.name}：{exc}")
            continue
        counts = Counter(item.grade for item in record.results)
        grades = " / ".join(f"{grade} {count} 项" for grade, count in counts.items())
        rows.append(LedgerRow("试算记录", record.organization, record.period,
                              f"{record.standard_number} {record.title}", grades, record.evaluated_at, str(path)))
    return rows, errors
