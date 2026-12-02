"""只消费应用层报告视图的 DOCX 写入器。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from uebench.application.benchmark_display import RESULT_INK, result_tone, threshold_gap
from uebench.application.reporting import ReportField, ReportView, CementReportView


from uebench.application.scientific_symbols import append_symbol_runs as _add_subscript


def _row(table, field: ReportField) -> None:
    cells = table.add_row().cells
    _add_subscript(cells[0].paragraphs[0], field.label)
    value = f"{field.value} {field.unit}".strip()
    _add_subscript(cells[1].paragraphs[0], value)
    for cell in cells:
        cell.paragraphs[0].paragraph_format.space_after = 0


class WordReportWriter:
    """创建文件时先写同目录临时文件，成功后原子替换目标。"""

    def write_industry(self, snapshot, path: Path, *, include_trace: bool = True) -> Path:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Cm, Pt, RGBColor

        snapshot.require_product_scope()
        document = Document()
        section = document.sections[0]
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(1.9)
        section.top_margin = section.bottom_margin = Cm(1.7)
        document.styles["Normal"].paragraph_format.space_after = Pt(3)
        for name, size in (("Normal", 10), ("Heading 1", 18), ("Heading 2", 12)):
            style = document.styles[name]
            style.font.name = "Microsoft YaHei"
            style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
            style.font.size = Pt(size)
            style.font.color.rgb = RGBColor.from_string("203A4F")
        heading = document.styles["Heading 2"].paragraph_format
        heading.space_before, heading.space_after = Pt(6), Pt(2)
        document.add_heading("能耗限额对标报告（指标试算）" if not include_trace else "能耗限额指标试算（测试）", 1)
        document.add_paragraph(f"{snapshot.standard_number}　{snapshot.title}")
        for label, value in (("评价对象", snapshot.organization), ("统计期", snapshot.period)):
            if value:
                document.add_paragraph(f"{label}：{value}")
        if snapshot.edition_note:
            document.add_paragraph(snapshot.edition_note)
        if snapshot.period_note:
            document.add_paragraph(snapshot.period_note)
        for item in snapshot.results:
            title = item.label if item.label.endswith(item.metric) else f"{item.label} · {item.metric}"
            document.add_heading(title, level=2)
            if item.grade == "暂不能判定":
                document.add_paragraph(item.grade)
            else:
                reading = document.add_paragraph()
                reading.add_run(f"{item.actual_text} {item.unit}　")
                grade = reading.add_run(item.grade)
                grade.font.color.rgb = RGBColor.from_string(RESULT_INK[result_tone(item.grade)][1:])
                grade.bold = True
                grade.font.size = Pt(13)
            limits = item.limits_text()
            if limits:
                document.add_paragraph(f"限额（{item.unit}）：{limits}")
            if gap := threshold_gap(item):
                document.add_paragraph(gap)
            if snapshot.format_version != "uebench.industry.1":
                if reason := item.inputs.get("待补或待核"):
                    document.add_paragraph(f"待补或待核：{reason}")
                fields = [(label, value) for label, value in item.inputs.items()
                          if label != "待补或待核" and value]
                if item.input_mode == "direct" and item.actual is not None and item.grade != "暂不能判定":
                    document.add_paragraph("直接录入单位指标，按上述适用限额对标。")
                if fields:
                    table = document.add_table(rows=1, cols=2)
                    table.style = "Table Grid"
                    borders = OxmlElement("w:tblBorders")
                    for side in ("top", "bottom", "left", "right", "insideH", "insideV"):
                        edge = OxmlElement("w:" + side)
                        edge.set(qn("w:val"), "single")
                        edge.set(qn("w:sz"), "4")
                        edge.set(qn("w:color"), "CBD8E1")
                        borders.append(edge)
                    table._tbl.tblPr.append(borders)
                    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
                    table.rows[0].cells[0].text = "基础数据与计算过程"
                    table.rows[0].cells[1].text = "数值或算式"
                    for cell in table.rows[0].cells:
                        shade = OxmlElement("w:shd")
                        shade.set(qn("w:fill"), "E6EFF4")
                        cell._tc.get_or_add_tcPr().append(shade)
                        cell.paragraphs[0].runs[0].bold = True
                    for label, value in fields:
                        cells = table.add_row().cells
                        cells[0].text = label
                        cells[1].text = value.replace("；第 ", "\n第 ")
            elif item.inputs:
                document.add_paragraph("　".join(f"{k}：{v}" for k, v in item.inputs.items()))
            document.add_paragraph(f"{item.reference}　{item.basis}")
        if not include_trace:
            return self._save(document, path)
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
        if trace_fields or snapshot.legacy_format_version:
            document.add_heading("试算追溯", level=2)
            if identity is None:
                document.add_paragraph("原记录为第 3 版，计算时的软件构建身份未记录。")
            trace_fields.extend((
                ("试算时间", snapshot.evaluated_at),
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

        document.add_heading(view.headings[0], level=1)
        first = document.add_table(rows=0, cols=2)
        first.style = "Table Grid"
        first.alignment = WD_TABLE_ALIGNMENT.CENTER
        for field in (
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
