"""桌面界面的应用入口及工作区操作。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .batch_export import BatchCoverage
    from .batch_roster import BatchRoster
    from .facade import ApplicationFacade
    from .management_records import LedgerRow, TrialArchive


class ExportManagementRecords(Protocol):
    def __call__(
        self, rows: Sequence[LedgerRow], target: Path, *, filters: str = "全部记录", coverage: BatchCoverage | None = None
    ) -> int: ...


@dataclass(frozen=True)
class DesktopServices:
    application: ApplicationFacade
    data_directory: Path
    trial_archive: TrialArchive
    create_batch_roster: Callable[[], BatchRoster]
    export_management_records: ExportManagementRecords
