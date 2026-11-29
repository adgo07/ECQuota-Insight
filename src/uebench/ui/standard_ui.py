"""桌面标准适配注册。正式评价资格由应用层批准范围决定。"""

from uebench.application.industry_benchmark import STANDARDS
from uebench.application.gb29446 import GB29446_STANDARD_ID
from uebench.application.standard_modules import GB16780_STANDARD_ID, GB21342_STANDARD_ID, GB30185_STANDARD_ID

from .cement_desktop import DESKTOP_ADAPTER as CEMENT_ADAPTER
from .coal_desktop import DESKTOP_ADAPTER as COAL_ADAPTER
from .coke_desktop import DESKTOP_ADAPTER as COKE_ADAPTER
from .industry_benchmark import IndustryDialog
from .standard_editors import DesktopStandardAdapter, StandardRequirements


def industry_requirements(_standard):
    return StandardRequirements("按指标试算可查看各工艺的限额、统计条件和依据。")


_INDUSTRY_ADAPTER = DesktopStandardAdapter(trial_dialog=IndustryDialog, requirements=industry_requirements)
_ADAPTERS = {
    GB29446_STANDARD_ID: COAL_ADAPTER,
    GB30185_STANDARD_ID: _INDUSTRY_ADAPTER,
    GB16780_STANDARD_ID: CEMENT_ADAPTER,
    GB21342_STANDARD_ID: COKE_ADAPTER,
}


def standard_adapter(standard_id: str | None) -> DesktopStandardAdapter | None:
    adapter = _ADAPTERS.get(standard_id)
    if adapter is None and standard_id in STANDARDS:
        return _INDUSTRY_ADAPTER
    return adapter


def evaluation_editors():
    return {standard_id: adapter.editor() for standard_id, adapter in _ADAPTERS.items() if adapter.editor is not None}
