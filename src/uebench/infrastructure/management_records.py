from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from docx import Document
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.cell import WriteOnlyCell
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from uebench import __version__
from uebench.application.management_records import trial_report_number, COLUMNS, ledger_period_dates, read_trial, trial_read_error
from uebench.application.reporting import build_report_view, report_filename, report_number
from uebench.domain.models import GRADE_LABELS


def _summary_period(period):
    span = ledger_period_dates(period)
    if span is None:
        return period
    start, end = span
    if start.year == end.year and (start.month, start.day, end.month, end.day) == (1, 1, 12, 31):
        return f"{start.year}年"
    return f"{start.isoformat()} 至 {end.isoformat()}"


_HEADER_NOTES = {
    "记录类型": "试算记录仅供参考，不能代替正式评价。可按记录类型筛选。",
    "记录标识": "用此列核对同一次评价或试算在对标台账和分项结果中的对应关系。",
    "保存的完整数值": "以文本保留原始精度。比较前请核对标准版本、产品、指标和单位。",
    "记录数": "统计本次导出的记录条数。同一家企业可能有多条记录，一条记录可含多个分项。",
    "导出说明": "报告未生成时请查看本列。记录仍计入汇总。",
}


def _ledger_sheet(workbook, title, headers, widths, freeze):
    sheet = workbook.create_sheet(title)
    sheet.freeze_panes = freeze
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = Worksheet.PAPERSIZE_A4
    sheet.oddHeader.center.text = f"企业对标台账 · {title}"
    sheet.oddFooter.left.text = datetime.now().strftime("导出于 %Y-%m-%d %H:%M")
    sheet.oddFooter.right.text = "第 &P 页 / 共 &N 页"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.row_dimensions[1].height = 25
    cells = []
    for index, (label, width) in enumerate(zip(headers, widths, strict=True), 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
        cell = WriteOnlyCell(sheet, value=label)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(vertical="center")
        if label in _HEADER_NOTES:
            cell.comment = Comment(_HEADER_NOTES[label], "单位产品能耗限额评价软件")
        cells.append(cell)
    sheet.append(cells)
    return sheet


_TEXT_ALIGNMENT = Alignment(vertical="top", wrap_text=True)


def _row(sheet, values):
    cells = []
    for value in values:
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"
            cell.alignment = _TEXT_ALIGNMENT
        cells.append(cell)
    sheet.append(cells)


def export_ledger(rows, target, application, writer, *, filters="全部记录", coverage=None):
    """发布完整压缩包；无法出具 Word 的记录在汇总表内说明。"""
    if not rows:
        raise ValueError("当前筛选没有可导出的记录。")
    if coverage is not None and (len(rows) != len(coverage.selected_keys)
                                 or {(r.kind, r.key) for r in rows} != coverage.selected_keys):
        raise ValueError("所选记录与已确认的批次范围不一致，请重新核对。")
    failures = 0
    with TemporaryDirectory(dir=target.parent) as scratch:
        staging = Path(scratch)
        workbook = Workbook(write_only=True)
        if coverage is not None:
            cover = workbook.create_sheet("导出范围")
            cover.column_dimensions["A"].width = 18
            cover.column_dimensions["B"].width = 84
            cover.row_dimensions[3].height = 46
            _row(cover, ("批次", coverage.name))
            _row(cover, ("批次统计年度", coverage.year))
            summary = WriteOnlyCell(cover, value=coverage.summary)
            summary.alignment = Alignment(wrap_text=True, vertical="center")
            cover.append(("导出范围", summary))
            _row(cover, ("记录口径", "正式评价和指标试算分别统计；下表逐项列出本次未包含的批次任务。"))
        sheet = _ledger_sheet(
            workbook, "对标台账", (*COLUMNS, "记录标识", "报告文件", "导出说明"),
            (16, 30, 27, 44, 26, 23, 34, 28, 36), "C2",
        )
        indicators = _ledger_sheet(
            workbook, "分项结果",
            (*COLUMNS[:4], "记录标识", "产品或生产线", "指标", "保存的完整数值", "单位", "分项结论"),
            (16, 30, 27, 44, 34, 26, 32, 34, 16, 20), "C2",
        )
        distribution = _ledger_sheet(
            workbook, "按统计期和标准", ("记录类型", "统计期", "标准", "记录数"),
            (16, 27, 52, 14), "B2",
        )
        printable = _ledger_sheet(
            workbook, "打印版", ("类型", "企业名称", "统计期", "标准", "保存的结果", "报告编号"),
            (12, 23, 20, 31, 25, 24), "B2",
        )
        info = _ledger_sheet(
            workbook, "导出信息", ("导出时间", "软件版本", "筛选条件", "报告编号", "记录标识", "规则版本", "计算器版本"),
            (24, 14, 42, 24, 42, 22, 24), "B2",
        )
        sheet.page_setup.fitToWidth = indicators.page_setup.fitToWidth = 2
        sheet.print_title_cols = indicators.print_title_cols = "A:B"
        printable.oddHeader.center.text = "企业对标台账 · 打印版（等级不代表准入结论，试算仅供核对）"
        exported_at = datetime.now().astimezone().isoformat(timespec="seconds")
        detail_count = 0
        counts = Counter((row.kind, _summary_period(row.period), row.standard) for row in rows)
        for key, count in sorted(counts.items()):
            _row(distribution, (*key, count))
        if coverage is not None:
            gaps = workbook.create_sheet("缺项清单")
            for letter, width in zip("ABCDEF", (34, 22, 21, 30, 50, 40), strict=True):
                gaps.column_dimensions[letter].width = width
            gaps.freeze_panes = "A2"
            gaps.append(("企业名称", "统计期", "适用标准", "产品或工序", "未纳入原因", "建议动作"))
            for gap in coverage.gaps:
                _row(gaps, (gap.organization, gap.period, gap.standard, gap.product, gap.reason, gap.action))
        archive = staging / "台账.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for index, row in enumerate(rows, 1):
                filename = number = revision = calculator = ""
                report = staging / f"{index}.docx"
                reason = ""
                trial = row.kind == "试算记录"
                record_id = row.key
                details = []
                try:
                    if trial:
                        record = read_trial(row)
                        number = trial_report_number(record)
                        revision, calculator = str(record.rule_revision), record.calculator_version
                        standard = record.standard_number
                        details = [(item.label, item.metric, item.actual, item.unit, item.grade)
                                   for item in record.results]
                        writer.write_industry(record, report, include_trace=True)
                    else:
                        saved = application.get_evaluation(row.key)
                        if saved is None:
                            raise ValueError("原记录已不存在，请刷新台账。")
                        result = saved[1]
                        number = report_number(result.evaluation_id)
                        standard = result.standard_number
                        revision = str(result.rule_revision)
                        calculator = result.calculator_version
                        details = [(item.line_name or result.product_name, item.indicator_name,
                                    str(item.actual_value) if item.actual_value is not None else "",
                                    item.unit, GRADE_LABELS[item.grade]) for item in result.results]
                        writer.write(build_report_view(*saved), report)
                    if coverage is not None:
                        document = Document(report)
                        paragraph = document.paragraphs[0].insert_paragraph_before() if document.paragraphs else document.add_paragraph()
                        paragraph.add_run(f"批次导出范围　{coverage.summary}").italic = True
                        document.save(report)
                except (ValueError, OSError, RuntimeError, LookupError) as exc:
                    if coverage is not None:
                        raise ValueError(f"{row.organization}的{row.kind}未能出具，批次文件未写入。{exc}") from exc
                    failures += 1
                    filename = ""
                    if trial and not details:
                        reason = trial_read_error(exc)
                    elif isinstance(exc, OSError):
                        reason = "无法写入报告，请检查文件夹权限和磁盘剩余空间。"
                    else:
                        reason = str(exc)
                else:
                    filename = report_filename(number, row.organization, standard, row.period)
                    if filename in bundle.NameToInfo:
                        filename = f"{filename[:-5]}-{index}.docx"
                    bundle.write(report, filename)
                _row(printable, (*row.columns()[:5], number if filename else "未生成"))
                _row(info, (exported_at, __version__, filters, number if filename else "", record_id, revision, calculator))
                for detail in details:
                    _row(indicators, (*row.columns()[:4], record_id, *detail))
                    detail_count += 1
                _row(sheet, (*row.columns(), record_id, filename, reason))
            sheet.auto_filter.ref = f"A1:I{len(rows) + 1}"
            indicators.auto_filter.ref = f"A1:J{detail_count + 1}"
            distribution.auto_filter.ref = f"A1:D{len(counts) + 1}"
            printable.auto_filter.ref = f"A1:F{len(rows)+1}"
            info.auto_filter.ref = f"A1:G{len(rows)+1}"
            xlsx = staging / "对标汇总.xlsx"
            workbook.save(xlsx)
            bundle.write(xlsx, xlsx.name)
        archive.replace(target)
    return failures
