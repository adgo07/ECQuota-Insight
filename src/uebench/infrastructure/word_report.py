"""只消费应用层报告视图的 DOCX 写入器。"""

from __future__ import annotations

import os
import re
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from uebench.application.benchmark_display import RESULT_INK, result_tone, threshold_gap
from uebench.application.record_time import trial_datetime_text
from uebench.application.industry_benchmark import TRIAL_USE_NOTE
from uebench.application.industry_display import phosphate_note, compact_actual, result_summary, silicon_batches
from uebench.application.reporting import GRADE_SCOPE, report_number, ReportField, ReportView, CementReportView


from uebench.application.scientific_symbols import append_symbol_runs as _add_subscript


def _row(table, field: ReportField) -> None:
    cells = table.add_row().cells
    _add_subscript(cells[0].paragraphs[0], field.label)
    value = f"{field.value} {field.unit}".strip()
    _add_subscript(cells[1].paragraphs[0], value)
    for cell in cells:
        cell.paragraphs[0].paragraph_format.space_after = 0


def add_page_numbers(document, label: str, company: str, standard: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    from docx.shared import Pt
    header = document.sections[0].header.paragraphs[0]
    company = " ".join(company.split())
    if len(company) > 22:
        company = company[:21] + "…"
    header.add_run(f"{company}　{standard}").font.size = Pt(9)
    footer = document.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run(label + "　")
    for text, code in (("第 ", "PAGE"), (" 页 / 共 ", "NUMPAGES")):
        footer.add_run(text)
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), code)
        footer._p.append(field)
    footer.add_run(" 页")


def report_archive_fields(record_id: str) -> tuple[ReportField, ...]:
    return (
        ReportField("report_number", "报告编号", report_number(record_id)),
        ReportField("record_id", "记录编号", record_id),
        ReportField("export_date", "导出日期", date.today().isoformat()),
    )


def add_report_signoff(document) -> None:
    if document.paragraphs:
        document.paragraphs[-1].paragraph_format.keep_with_next = True
    document.add_heading("签核信息", level=1).paragraph_format.keep_with_next = True
    document.add_paragraph("编制人：________　审核人：________　批准人：________").paragraph_format.keep_with_next = True
    document.add_paragraph("数据截止日期（如适用，由编制人填写）：________")


def _trial_table(document, headers, rows, widths):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm

    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.autofit = False
    for column, width in zip(table.columns, widths, strict=True):
        column.width = Cm(width)
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for cell, label, width in zip(table.rows[0].cells, headers, widths, strict=True):
        cell.text = label
        cell.width = Cm(width)
        shade = OxmlElement("w:shd")
        shade.set(qn("w:fill"), "E6EFF4")
        cell._tc.get_or_add_tcPr().append(shade)
        cell.paragraphs[0].runs[0].bold = True
    for values in rows:
        for cell, value, width in zip(table.add_row().cells, values, widths, strict=True):
            cell.width = Cm(width)
            cell.text = value


_TRIAL_VALUE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_TRIAL_INPUT_LABEL = re.compile(r"(.+?)（([A-Za-z%％℃°·()³²0-9/]+)）")
_TRIAL_FORMULAS = ("合格基准产量", "指标计算式")


def _trial_input_columns(label, value):
    if _TRIAL_VALUE.fullmatch(value) and (match := _TRIAL_INPUT_LABEL.fullmatch(label)):
        return match[1], value, match[2]
    return label, value.replace("；第 ", "\n第 "), ""


def _trial_report_inputs(document, snapshot):
    inputs = {}
    all_batches = {}
    for item in snapshot.results:
        batch = silicon_batches(snapshot, item)
        if batch:
            all_batches.setdefault(batch, []).append(item.metric)
        for label, value in item.inputs.items():
            if not value or label in {"待补或待核", *_TRIAL_FORMULAS}:
                continue
            if batch and label.startswith("合格产品Si实际成分") and label.endswith(" · 基础量"):
                continue
            inputs.setdefault((label, value), []).append(item.metric)
    document.add_heading("基础数据", level=2)
    if inputs:
        label_counts = Counter(label for label, _ in inputs)
        rows = []
        for (label, value), metrics in inputs.items():
            name, reading, unit = _trial_input_columns(label, value)
            if label_counts[label] > 1:
                name += " · " + " / ".join(metrics)
            rows.append((name, reading, unit))
        _trial_table(document, ("项目", "数值", "单位"), rows, (6.1, 8.7, 2.4))
    if not (inputs or all_batches):
        document.add_paragraph("本记录未提供原始能源或产量明细。")
    for batch, metrics in all_batches.items():
        document.add_paragraph("硅铁分批数据 · " + " / ".join(metrics))
        _trial_table(document, ("批次", "实际硅含量（%）", "合格实物产量（t）"),
                     ((f"第 {i} 批", assay, quantity) for i, (assay, quantity) in enumerate(batch, 1)),
                     (3.2, 7.0, 7.0))

    document.add_heading("计算说明", level=2)
    base_production = Counter(item.inputs.get("合格基准产量") for item in snapshot.results)
    for value, count in base_production.items():
        if value and count > 1:
            document.add_paragraph(f"共用合格基准产量：{value}")
    for item in snapshot.results:
        document.add_heading(item.metric, level=3)
        if reason := item.inputs.get("待补或待核"):
            document.add_paragraph(f"待补或待核：{reason}")
        elif item.input_mode == "direct":
            document.add_paragraph("采用填报方已核定的单位指标。复核原始能耗和产量时，请查阅填报方的计量资料。")
        for label in _TRIAL_FORMULAS:
            if value := item.inputs.get(label):
                if label == "合格基准产量" and base_production[value] > 1:
                    continue
                document.add_paragraph(f"{label}：{value}")
        document.add_paragraph(f"{item.reference}　{item.basis}")


class WordReportWriter:
    """创建文件时先写同目录临时文件，成功后原子替换目标。"""

    def write_industry(self, snapshot, path: Path, *, include_trace: bool = True) -> Path:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Cm, Pt, RGBColor

        snapshot.require_product_scope()
        document = Document()
        section = document.sections[0]
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(1.9)
        section.top_margin = section.bottom_margin = Cm(1.7)
        normal = document.styles["Normal"].paragraph_format
        normal.space_after = Pt(2)
        normal.line_spacing = Pt(14)
        for name, size in (("Normal", 10), ("Heading 1", 18), ("Heading 2", 12), ("Heading 3", 11)):
            style = document.styles[name]
            style.font.name = "Microsoft YaHei"
            style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
            style.font.size = Pt(size)
            style.font.color.rgb = RGBColor.from_string("203A4F")
        heading = document.styles["Heading 2"].paragraph_format
        heading.space_before, heading.space_after = Pt(6), Pt(2)
        subheading = document.styles["Heading 3"].paragraph_format
        subheading.space_before, subheading.space_after = Pt(4), Pt(2)
        document.add_heading("能耗限额指标试算", 1)
        document.add_paragraph(f"{snapshot.standard_number}　{snapshot.title}")
        document.add_paragraph(result_summary(snapshot.results))
        document.add_paragraph(TRIAL_USE_NOTE)
        reminder = phosphate_note(snapshot.standard_id, (item.label for item in snapshot.results))
        if reminder:
            document.add_paragraph(reminder)
        document.add_paragraph(snapshot.rule_source_note)
        for label, value in (("企业名称", snapshot.organization), ("统计期", snapshot.period)):
            document.add_paragraph(f"{label}：{value or '原记录未采集'}")
        from uebench.application.management_records import trial_report_number
        number = trial_report_number(snapshot)
        document.add_paragraph(f"试算报告编号：{number}")
        add_page_numbers(document, number, snapshot.organization, snapshot.standard_number)
        document.add_paragraph(f"试算时间：{trial_datetime_text(snapshot.evaluated_at)}")
        document.add_paragraph(f"导出日期：{date.today().isoformat()}")
        if snapshot.edition_note:
            document.add_paragraph(snapshot.edition_note)
        if snapshot.period_note:
            document.add_paragraph(snapshot.period_note)
        document.add_heading("指标结果与适用限额", level=2)
        for item in snapshot.results:
            title = item.label if item.label.endswith(item.metric) else f"{item.label} · {item.metric}"
            document.add_heading(title, level=3)
            if item.grade == "暂不能判定":
                document.add_paragraph(item.grade)
            else:
                reading = document.add_paragraph()
                reading.add_run(f"{compact_actual(item)} {item.unit}　")
                grade = reading.add_run(item.grade)
                grade.font.color.rgb = RGBColor.from_string(RESULT_INK[result_tone(item.grade)][1:])
                grade.bold = True
                grade.font.size = Pt(13)
            limits = item.limits_text()
            if limits:
                document.add_paragraph(f"限额（{item.unit}）：{limits}")
            if gap := threshold_gap(item):
                document.add_paragraph(gap)
            if not include_trace:
                document.add_paragraph(f"{item.reference}　{item.basis}")
        if not include_trace:
            return self._save(document, path)
        document.add_heading("附录　复核资料", level=1).paragraph_format.page_break_before = True
        _trial_report_inputs(document, snapshot)
        trace_fields = []
        if identity := snapshot.build_identity:
            identity_kind = {
                "embedded": "嵌入构建",
                "source": "源码运行",
                "executable": "可执行文件",
                "unavailable": "构建身份不可用",
            }[identity.kind]
            trace_fields.extend((
                ("软件版本", identity.product_version),
                ("构建身份来源", identity_kind),
                ("构建通道", identity.build_channel),
                ("发布标签", identity.release_tag),
                ("候选构建", identity.candidate_id),
                ("源码提交", identity.source_commit),
                ("构建时源码有未提交修改", {True: "是", False: "否"}.get(identity.source_dirty)),
                ("构建时间", identity.build_time_utc),
                ("构建内容 SHA256", identity.content_sha256),
            ))
        document.add_heading("试算追溯", level=2)
        if identity is None and snapshot.legacy_format_version:
            document.add_paragraph("原记录为第 3 版，计算时的软件构建身份未记录。")
        trace_fields.extend((
            ("标准原文 SHA256", snapshot.source_sha256),
            ("试算规则版本", snapshot.rule_revision),
            ("计算器版本", snapshot.calculator_version),
            ("数值契约版本", snapshot.numeric_contract_version),
            ("数值配置", snapshot.numeric_profile_id),
            ("数值行为版本", snapshot.numeric_behavior_version),
        ))
        for label, value in trace_fields:
            if value:
                document.add_paragraph(f"{label}：{value}")
        for item in snapshot.results:
            if item.grade != "暂不能判定":
                document.add_paragraph(f"{item.metric}判定用值：{item.actual} {item.unit}")
            if item.numeric_subprofile:
                document.add_paragraph(f"{item.label} · {item.metric}数值子配置：{item.numeric_subprofile}")
        return self._save(document, path)

    def write(self, view: ReportView | CementReportView, path: Path) -> Path:
        if isinstance(view, CementReportView):
            from .cement_word_report import write_cement_report

            return write_cement_report(view, path)
        from docx import Document
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Cm, Pt, RGBColor
        from docx.oxml.ns import qn

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = Document()
        section = document.sections[0]
        section.top_margin = Cm(1.6)
        section.bottom_margin = Cm(1.6)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.9)
        section.page_height = Cm(29.7)
        section.page_width = Cm(21)
        normal = document.styles["Normal"]
        normal.font.name = "Microsoft YaHei"
        normal.font.size = Pt(9)
        normal._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        normal.paragraph_format.space_after = Pt(2)
        heading = document.styles["Heading 1"]
        heading.font.name = "Microsoft YaHei"
        heading._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        heading.font.size = Pt(11)
        heading.font.color.rgb = RGBColor(24, 55, 83)
        heading.paragraph_format.space_before = Pt(7)
        heading.paragraph_format.space_after = Pt(3)
        title_style = document.styles["Title"]
        title_style.font.name = "Microsoft YaHei"
        title_style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        title_style.font.size = Pt(15)
        title_style.font.bold = True
        title_style.font.color.rgb = RGBColor(0, 0, 0)
        title_style.paragraph_format.space_after = Pt(6)
        # Word 内置 Title 有时携带蓝色下边框；清除样式与段落边框。
        for element in (title_style._element,):
            ppr = element.pPr
            if ppr is not None:
                border = ppr.find(qn("w:pBdr"))
                if border is not None:
                    ppr.remove(border)
        title = document.add_paragraph(style="Title")
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _add_subscript(title, view.title)
        if title._p.pPr is not None:
            border = title._p.pPr.find(qn("w:pBdr"))
            if border is not None:
                title._p.pPr.remove(border)

        add_page_numbers(document, report_number(view.record_id),
                         view.organization.value if view.organization else "", view.standard.value.split(" 选煤")[0])
        document.add_paragraph(GRADE_SCOPE)
        document.add_heading(view.headings[0], level=1)
        first = document.add_table(rows=0, cols=2)
        first.style = "Table Grid"
        first.alignment = WD_TABLE_ALIGNMENT.CENTER
        for field in (
            *report_archive_fields(view.record_id),
            view.standard, view.evaluation_date, view.evaluated_at,
            view.organization, view.period, view.enterprise_type, view.process_type,
            view.electricity, view.raw_coal, view.factor,
        ):
            if field is not None:
                _row(first, field)

        document.add_heading(view.headings[1], level=1)
        result = document.add_table(rows=0, cols=2)
        result.style = "Table Grid"
        for field in (view.actual, view.grade, *view.thresholds):
            _row(result, field)
            if field is view.grade:
                for run in result.rows[-1].cells[1].paragraphs[0].runs:
                    run.bold = True
                    run.font.color.rgb = RGBColor.from_string(RESULT_INK[result_tone(field.value)][1:])

        if view.gap:
            document.add_paragraph(view.gap)
        document.add_heading(view.headings[2], level=1)
        for line in view.explanation:
            _add_subscript(document.add_paragraph(), line)
        for warning in view.warnings:
            _add_subscript(document.add_paragraph(), warning)

        document.add_heading(view.headings[3], level=1)
        scope = document.add_paragraph()
        _add_subscript(scope, f"{view.scope.label}：{view.scope.value}")
        for basis in view.basis:
            document.add_paragraph(basis)
        # 历史记录不得宣称原评价已采用后来批准的映射。
        document.add_paragraph(view.mapping_adoption)
        add_report_signoff(document)

        return self._save(document, path)

    @staticmethod
    def _save(document, path: Path) -> Path:
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix=f".{path.stem}-", suffix=".docx", dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
            document.save(temporary)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return path
