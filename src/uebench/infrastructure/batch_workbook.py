"""读取企业名单工作簿，保留原始单元格类型和值。"""
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from uebench.application.batch_inputs import RosterCell
from uebench.application.batch_roster import RosterImportError, RosterSheet


_CELL_KINDS = {"s": "text", "inlineStr": "text", "f": "formula", "e": "error"}
# 标准库 ElementTree 与可选 lxml 的 XML 语法异常均继承 SyntaxError。
_FORMAT_ERRORS = (BadZipFile, InvalidFileException, LookupError, SyntaxError, ValueError)
_IMPORT_ERROR = "无法读取 Excel 名单，请检查工作簿，或另存为新的 .xlsx 文件后重试。"


def _roster_rows(sheet) -> Iterator[tuple[RosterCell, ...]]:
    try:
        for row in sheet.iter_rows():
            yield tuple(RosterCell(cell.value, _CELL_KINDS.get(cell.data_type, "other")) for cell in row)
    except _FORMAT_ERRORS as exc:
        raise RosterImportError(_IMPORT_ERROR) from exc


@contextmanager
def read_roster_workbook(path: Path) -> Iterator[Iterable[RosterSheet]]:
    with path.open("rb") as source:
        try:
            workbook = load_workbook(source, read_only=True, data_only=False)
        except _FORMAT_ERRORS as exc:
            raise RosterImportError(_IMPORT_ERROR) from exc
        with closing(workbook):
            yield (
                (sheet.title, _roster_rows(sheet))
                for sheet in workbook
                if sheet.sheet_state == "visible"
            )
