"""水泥与焦炭正式报告的分项表格布局。"""

from pathlib import Path

from uebench.application.scientific_symbols import display_unit
from uebench.application.benchmark_display import RESULT_FILL, result_tone
from uebench.application.reporting import CementReportView, grade_summary
from uebench.application.coke_reporting import CokeReportView
from uebench.application.scientific_symbols import append_symbol_runs as _text
from uebench.application.reporting import GRADE_SCOPE, report_number
from .word_document import add_page_numbers, add_report_signoff, report_archive_fields, save_document


def write_sectioned_report(view: CementReportView, path: Path) -> Path:
    from docx import Document
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    is_coke_report = isinstance(view, CokeReportView)
    cell_paragraph_spacing = Pt(1 if is_coke_report else 3)
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(1.6)
    section.left_margin = section.right_margin = Cm(1.9)
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        style = document.styles[name]
        style.font.name = "Microsoft YaHei"
        style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.font.size = Pt(15 if name == "Title" else 11 if name.startswith("Heading") else 9)
        style.paragraph_format.space_after = Pt(4 if name != "Normal" else 2)
        style.paragraph_format.space_before = Pt(6 if name.startswith("Heading") else 0)
        if style._element.pPr is not None:
            borders = style._element.pPr.find(qn("w:pBdr"))
            if borders is not None:
                style._element.pPr.remove(borders)
    title = document.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _text(title, view.title)

    def table(headers, rows, widths):
        output = document.add_table(rows=1, cols=len(headers))
        output.style = "Table Grid"
        output.alignment = WD_TABLE_ALIGNMENT.CENTER
        output.autofit = False
        for col, width in zip(output.columns, widths, strict=True):
            col.width = Cm(width)
        for cell, label in zip(output.rows[0].cells, headers, strict=True):
            _text(cell.paragraphs[0], label)
            shade = OxmlElement("w:shd")
            shade.set(qn("w:fill"), "EAF1F7")
            cell._tc.get_or_add_tcPr().append(shade)
            for run in cell.paragraphs[0].runs:
                run.bold = True
        repeat = OxmlElement("w:tblHeader")
        output.rows[0]._tr.get_or_add_trPr().append(repeat)
        for values in rows:
            row = output.add_row()
            for label, cell, value in zip(headers, row.cells, values, strict=True):
                _text(cell.paragraphs[0], value)
                if label == "等级":
                    shade = OxmlElement("w:shd")
                    shade.set(qn("w:fill"), RESULT_FILL[result_tone(value)][1:])
                    cell._tc.get_or_add_tcPr().append(shade)
                    for run in cell.paragraphs[0].runs:
                        run.bold = True
        has_data_rows = len(output.rows) > 1
        for index, row in enumerate(output.rows):
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell, width in zip(row.cells, widths, strict=True):
                cell.width = Cm(width)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = (
                        not is_coke_report and has_data_rows and index == 0
                    )
                    paragraph.paragraph_format.space_after = cell_paragraph_spacing
                    paragraph.paragraph_format.space_before = cell_paragraph_spacing
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            item = OxmlElement("w:" + side)
            for attr, value in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
                item.set(qn("w:" + attr), value)
            borders.append(item)
        output._tbl.tblPr.append(borders)
        if not is_coke_report:
            document.add_paragraph().paragraph_format.space_after = Pt(0)
        return output

    document.add_paragraph(GRADE_SCOPE)
    document.add_heading("评价信息", level=1)
    information = (*report_archive_fields(view.record_id), *view.information)
    table(("项目", "内容"), ((f.label, f"{f.value} {f.unit}".strip()) for f in information), (4.5, 12.7))
    if not is_coke_report:
        document.add_paragraph("分项结果：" + grade_summary(m.grade for line in view.lines for m in line.metrics))
        document.add_paragraph("有效上限为按该指标适用的海拔或熟料配比修正后的限值。")
    for line in view.lines:
        document.add_heading(line.name, level=1)
        mode = document.add_paragraph("生产模式：" + line.mode)
        if not is_coke_report:
            mode.paragraph_format.keep_with_next = True
        if is_coke_report:
            table(("指标", "实际值", "等级"),
                  ((m.name, f"{m.actual} {m.unit}", m.grade) for m in line.metrics), (6.2, 6, 5))
            table(("等级限额", "修正前", "修正后（判级用）"),
                  ((base.label.removesuffix("基准限额"), f"{base.value} {base.unit}", f"{limit.value} {limit.unit}")
                   for m in line.metrics for base, limit in zip(m.base_thresholds, m.thresholds, strict=True)),
                  (6.2, 6, 5))
        else:
            table(("指标", "实际值", "单位", "等级", "基准上限（1/2/3级）", "有效上限（1/2/3级）"),
                  ((m.name, m.actual, m.unit, m.grade,
                    " / ".join(f.value for f in m.base_thresholds) or "—",
                    " / ".join(f.value for f in m.thresholds) or "—") for m in line.metrics),
                  (3.4, 1.7, 1.6, 1.5, 4.5, 4.5))
        for metric in line.metrics:
            if metric.comparison:
                _text(document.add_paragraph(), f"{metric.name}：{metric.comparison}")
        document.add_heading("输入数据", level=2)
        pairs = []
        fields = list(line.inputs)
        for index in range(0, len(fields), 2):
            row = []
            for field in fields[index:index + 2]:
                row.extend((field.label, f"{field.value} {display_unit(field.unit)}".strip()))
            pairs.append(row + [""] * (4 - len(row)))
        table(("输入项", "保存值", "输入项", "保存值"), pairs, (4.3, 4.3, 4.3, 4.3))
        document.add_heading("判级依据" if line.document_calculations else "计算与判级依据", level=2)
        calculation_basis = line.basis if line.document_calculations else (*line.calculations, *line.basis)
        for index, text in enumerate(calculation_basis):
            paragraph = document.add_paragraph()
            if is_coke_report and index < len(calculation_basis) - 1:
                paragraph.paragraph_format.keep_with_next = True
            _text(paragraph, text)
    if view.shared:
        document.add_heading("共用系统分摊", level=1)
        for text in view.shared:
            _text(document.add_paragraph(), text)
    if is_coke_report:
        document.add_heading("统计范围与说明", level=1)
        for text in view.explanations:
            _text(document.add_paragraph(), text)
    else:
        document.add_paragraph("统计范围、修正顺序和软件解释见复核附录，使用结果前请一并核对。")
    add_report_signoff(document)
    if not is_coke_report:
        document.add_heading("附录　统计范围与软件解释", level=1).paragraph_format.page_break_before = True
        for text in view.document_explanations or view.explanations:
            _text(document.add_paragraph(), text)
    if any(line.document_calculations for line in view.lines):
        document.add_heading("附录　计算明细", level=1)
        document.add_paragraph("计算量通常保留两位小数，临界结果列出完整比较值。等级依据保存的完整计算值。")
        for line in view.lines:
            if line.document_calculations:
                document.add_heading(line.name, level=2)
                for text in line.document_calculations:
                    _text(document.add_paragraph(), text)
    fields = {f.label: f.value for f in view.information}
    add_page_numbers(document, report_number(view.record_id), fields.get("企业名称", ""),
                     " ".join(fields.get("标准", "").split()[:2]))
    return save_document(document, path)
