"""正式 Word 报告共用的归档信息和文件写入。"""

import os
import tempfile
from datetime import date
from pathlib import Path

from uebench.application.reporting import ReportField, report_number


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


def save_document(document, path: Path) -> Path:
    """写入同目录的临时文件，保存成功后原子替换目标。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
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
