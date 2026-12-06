"""读取企业名单工作簿，保留原始单元格类型和值。"""
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from openpyxl import load_workbook

from uebench.application.batch_inputs import RosterCell
from uebench.application.batch_roster import RosterSheet


_CELL_KINDS = {"s": "text", "inlineStr": "text", "f": "formula", "e": "error"}


def _roster_rows(rows) -> Iterator[tuple[RosterCell, ...]]:
    for row in rows:
        yield tuple(RosterCell(cell.value, _CELL_KINDS.get(cell.data_type, "other")) for cell in row)


@contextmanager
def read_roster_workbook(path: Path) -> Iterator[Iterable[RosterSheet]]:
    with closing(load_workbook(path, read_only=True, data_only=False)) as workbook:
        yield (
            (sheet.title, _roster_rows(sheet.iter_rows()))
            for sheet in workbook
            if sheet.sheet_state == "visible"
        )
