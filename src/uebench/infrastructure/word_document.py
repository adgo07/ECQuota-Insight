"""正式 Word 报告共用的归档信息和文件写入。"""

import os
import tempfile
from datetime import date
from pathlib import Path

from uebench.application.reporting import ReportField


def report_archive_fields(record_id: str) -> tuple[ReportField, ...]:
    return (
        ReportField("report_number", "报告编号", record_id),
        ReportField("issued_date", "出具日期", date.today().isoformat()),
    )


def add_report_signoff(document) -> None:
    document.add_heading("签核信息", level=1)
    document.add_paragraph("编制人：________　审核人：________　批准人：________")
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
