"""本批次导出时以任务绑定的记录为准，区分缺项与筛选排除。"""
from dataclasses import dataclass
import re

from .batch_roster import record_matches_organization
from .management_records import LedgerRow


@dataclass(frozen=True)
class ExportGap:
    organization: str
    period: str
    standard: str
    product: str
    reason: str
    action: str
    excluded: bool = False


@dataclass(frozen=True)
class BatchCoverage:
    name: str
    year: str
    companies: int
    tasks: int
    selected_companies: int
    selected_keys: frozenset[tuple[str, str]]
    formal: int
    trial: int
    gaps: tuple[ExportGap, ...]

    @property
    def missing(self):
        return sum(not gap.excluded for gap in self.gaps)

    @property
    def summary(self):
        label = "部分导出" if self.gaps else "本批次全部任务"
        return (f"{label} · 名单 {self.companies} 家 / {self.tasks} 项，"
                f"本次选入 {self.selected_companies} 家 / {self.formal + self.trial} 项"
                f"（正式 {self.formal} 项、仅试算 {self.trial} 项），"
                f"未取得本批记录 {self.missing} 项，筛选排除 {len(self.gaps) - self.missing} 项。")

    def suggested_filename(self):
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.name).strip(" .")[:50] or "企业能耗对标"
        year = self.year if re.fullmatch(r"\d{4}", self.year) else "跨期"
        suffix = "部分" if self.gaps else "全部任务"
        return f"{name}_{year}_{self.companies}家_选入{self.formal + self.trial}项（{suffix}）.zip"


def task_period(task):
    return " ".join(filter(None, (task.year, task.period)))


def task_standard(task):
    return task.standard_id.replace("gb-", "GB ", 1) or task.standard_hint or "待选择标准"


def linked_record(task, records):
    row = records.get((task.record_kind, task.record_key))
    if task.state == "已完成" and record_matches_organization(row, task.organization.strip()):
        return row
    return None


def batch_ledger_rows(roster, records):
    indexed = {(row.kind, row.key): row for row in records}
    rows = []
    for task in roster.rows:
        record = linked_record(task, indexed)
        if record:
            rows.append(record)
        else:
            state = "记录待核对" if task.record_key else task.state
            rows.append(LedgerRow(state, task.organization, task_period(task), task_standard(task),
                                  task.reason or "尚无本任务结果", "", ""))
    return rows


def batch_coverage(roster, records, visible):
    records = tuple(records)
    tasks = roster.rows
    indexed = {(row.kind, row.key): row for row in records}
    selected = {(row.kind, row.key) for row in visible if row.key}
    history_names = {row.organization.strip() for row in records}
    gaps = []
    included = []
    for task in tasks:
        record = linked_record(task, indexed)
        if record and (record.kind, record.key) in selected:
            included.append(record)
            continue
        if record:
            reason, action = "已办理，当前筛选排除", "调整筛选范围后重新导出"
        elif task.record_key:
            reason, action = "绑定记录缺失、损坏或企业名称不一致", "回到批次核对原记录"
        elif task.reason:
            reason, action = task.reason, "补齐资料并保存对应任务"
        elif task.organization.strip() in history_names:
            reason, action = "有同名历史记录，本任务尚无绑定结果", "按本批年度、期间和标准办理"
        else:
            reason, action = "尚无本任务记录", "在批量对标工作台开始或继续办理"
        gaps.append(ExportGap(task.organization, task_period(task), task_standard(task), task.product,
                              reason, action, record is not None))
    formal = sum(row.kind == "正式记录" for row in included)
    years = {task.year for task in tasks}
    year = next(iter(years)) if len(years) == 1 else "跨年度"
    return BatchCoverage(roster.name, year, len({task.organization for task in tasks}),
                         len(tasks), len({r.organization for r in included}),
                         frozenset((r.kind, r.key) for r in included),
                         formal, len(included) - formal, tuple(gaps))
