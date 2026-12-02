from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from uebench.application.management_records import COLUMNS, read_trial
from uebench.domain.models import GRADE_LABELS


def _row(sheet, values):
    cells = []
    for value in values:
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"
        cells.append(cell)
    sheet.append(cells)


def export_ledger(rows, target, application, writer):
    """发布完整压缩包；无法出具 Word 的记录在汇总表内说明。"""
    if not rows:
        raise ValueError("当前筛选没有可导出的记录。")
    failures = 0
    with TemporaryDirectory(dir=target.parent) as scratch:
        staging = Path(scratch)
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("对标台账")
        sheet.append((*COLUMNS, "报告文件", "导出说明"))
        indicators = workbook.create_sheet("分项结果")
        indicators.append((*COLUMNS[:4], "产品或生产线", "指标", "保存的完整数值", "单位", "分项结论"))
        distribution = workbook.create_sheet("按统计期和标准")
        distribution.append(("记录类型", "统计期", "标准", "记录数"))
        counts = Counter((row.kind, row.period, row.standard) for row in rows)
        for key, count in sorted(counts.items()):
            _row(distribution, (*key, count))
        archive = staging / "台账.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for index, row in enumerate(rows, 1):
                filename = f"{row.kind}-{index:04d}.docx"
                report = staging / filename
                reason = ""
                try:
                    if row.kind == "试算记录":
                        record = read_trial(Path(row.key))
                        writer.write_industry(record, report, include_trace=True)
                        details = [(item.label, item.metric, item.actual, item.unit, item.grade)
                                   for item in record.results]
                    else:
                        application.export_word_report(row.key, report)
                        saved = application.get_evaluation(row.key)
                        if saved is None:
                            raise ValueError("原记录已不存在，请刷新台账。")
                        result = saved[1]
                        details = [(item.line_name or result.product_name, item.indicator_name,
                                    str(item.actual_value) if item.actual_value is not None else "",
                                    item.unit, GRADE_LABELS[item.grade]) for item in result.results]
                except (ValueError, OSError, RuntimeError, KeyError) as exc:
                    failures += 1
                    filename, reason = "", str(exc)
                else:
                    bundle.write(report, filename)
                    for detail in details:
                        _row(indicators, (*row.columns()[:4], *detail))
                _row(sheet, (*row.columns(), filename, reason))
            xlsx = staging / "对标汇总.xlsx"
            workbook.save(xlsx)
            bundle.write(xlsx, xlsx.name)
        archive.replace(target)
    return failures
