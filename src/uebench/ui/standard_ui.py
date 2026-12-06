"""桌面标准适配注册。正式评价资格由应用层批准范围决定。"""

from uebench.application.scientific_symbols import display_unit
from uebench.application.industry_benchmark import STANDARDS, load_rules
from uebench.application.gb29446 import GB29446_STANDARD_ID
from uebench.application.standard_modules import GB16780_STANDARD_ID, GB21342_STANDARD_ID, GB30185_STANDARD_ID

from .cement_desktop import DESKTOP_ADAPTER as CEMENT_ADAPTER
from .coal_desktop import DESKTOP_ADAPTER as COAL_ADAPTER
from .coke_desktop import DESKTOP_ADAPTER as COKE_ADAPTER
from .industry_benchmark import IndustryDialog
from .standard_editors import DesktopStandardAdapter, StandardRequirements


def industry_requirements(standard):
    try:
        specification, revision = load_rules(standard)
    except (OSError, ValueError):
        return StandardRequirements("本机试算规则无法读取，请通过官方来源核对限值。", rows=())
    rows = []
    row_basis = []
    for row in specification["rows"]:
        label, separator, tail = row["label"].rpartition(" · ")
        product = label if separator and tail == row["metric"] else row["label"]
        operator = "≥" if row.get("comparison") == "gte" else "≤"
        limits = "；".join(
            f"{row.get('criterion') or str(level) + '级'} {operator} {value}"
            for level, value in enumerate(row["limits"], 1) if value is not None
        )
        rows.append((product, row["metric"], display_unit(row["unit"]), limits, row["reference"]))
        row_basis.append(f"{product} · {row['metric']}\n{row['basis']}")
    return StandardRequirements(
        "下表列出试算规则中的基准限值。部分指标的适用限值需结合工况计算。"
        f"试算规则版本：{revision[:12]}。选择指标可查看统计口径。",
        rows=tuple(rows),
        headers=("产品 / 工艺", "指标", "单位", "基准限值", "原文条款"),
        row_basis=tuple(row_basis),
    )


_INDUSTRY_ADAPTER = DesktopStandardAdapter(trial_dialog=IndustryDialog, requirements=industry_requirements)
_ADAPTERS = {
    GB29446_STANDARD_ID: COAL_ADAPTER,
    GB30185_STANDARD_ID: _INDUSTRY_ADAPTER,
    "gb-21341-2022": DesktopStandardAdapter(
        trial_dialog=IndustryDialog,
        requirements=industry_requirements,
        scope_text="涉及铁合金矿热炉、精炼电炉和高炉生产的九种产品。"
                   "无熔剂法、产品成分等适用条件见下表及标准原文第 1、3 章。",
    ),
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
