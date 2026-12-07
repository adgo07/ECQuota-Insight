"""批次表单支持的可选原始字段。精确列名同时用于导入与帮助。"""
from dataclasses import dataclass
import re
from typing import Literal

from uebench.application.gb29446 import GB29446_STANDARD_ID
from uebench.application.standard_modules import GB16780_STANDARD_ID, GB21342_STANDARD_ID
from uebench.domain.gb16780 import INPUTS as CEMENT_INPUTS
from uebench.domain.gb21342 import LABELS
from uebench.domain.models import parse_decimal


FORM_COLUMNS = {
    GB29446_STANDARD_ID: {
        "统计期内选煤电力消耗量（kW·h）": "electricity_consumption",
        "统计期内入选原煤量（t）": "raw_coal_input",
    },
    GB16780_STANDARD_ID: {
        "水泥第1条生产线熟料自产总产量（t）": "clinker.production_t",
        "水泥第1条生产线生产水泥消耗的熟料总量（t）": "cement.clinker_consumption_t",
        "水泥第1条生产线水泥总产量（t）": "cement.production_t",
    },
    GB21342_STANDARD_ID: {
        label + ("（t）" if key == "dry_coke_output_t" else "（kgce）"): key
        for key, label in LABELS.items()
    },
}
NUMERIC_HEADERS = {name for group in FORM_COLUMNS.values() for name in group}
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
PASTE_GUIDANCE = "粘贴只读取企业名称、标准编号、主要产品、所属行业、统计年度和统计期。业务数值请通过 XLSX / CSV 文件导入。"
FILE_GUIDANCE = "业务数值可按专用表头从 XLSX / CSV 预填。XLSX 须在文本单元格填写十进制数值。"


@dataclass(frozen=True, slots=True)
class RosterCell:
    """工作簿单元格的原始值和类型，保留是否以文本填写的信息。"""

    value: object
    kind: Literal["text", "formula", "error", "other"]


def read_form_inputs(raw, standard_id, pos, info, *, from_file):
    values = {}
    for name, cell in raw.items():
        if name not in NUMERIC_HEADERS:
            continue
        value = cell.value if isinstance(cell, RosterCell) else cell
        if value in (None, ""):
            continue
        reason = ""
        if not from_file:
            reason = "业务数值请通过 XLSX 文本单元格或 CSV 文件导入"
        elif name not in FORM_COLUMNS.get(standard_id, {}):
            reason = "列与本行已识别的标准不匹配"
        elif not isinstance(value, str) or (isinstance(cell, RosterCell) and cell.kind != "text"):
            reason = "须使用文本单元格，计算公式、错误值和数值单元格均跳过"
        elif not _DECIMAL.fullmatch(value.strip()):
            reason = "请填入数字，例如 120 或 123.45，单位只写在表头"
        else:
            try:
                parsed = parse_decimal(value.strip(), field_name=name)
                key = FORM_COLUMNS[standard_id][name]
                if standard_id == GB16780_STANDARD_ID:
                    if parsed < 0 or (CEMENT_INPUTS[key][2] and parsed == 0):
                        reason = "产量必须大于 0" if CEMENT_INPUTS[key][2] else "消耗量不能为负数"
                elif (standard_id == GB29446_STANDARD_ID or key == "dry_coke_output_t") and parsed <= 0:
                    reason = "数值必须大于 0"
            except ValueError as exc:
                reason = str(exc)
        source = f"{pos} {name}"
        if reason:
            info.skipped_inputs.append(f"{source}（{reason}）")
        else:
            values[name] = value.strip()
            info.accepted_inputs.append(source)
    return values


def column_guide():
    groups = zip(("选煤", "水泥（仅第 1 条生产线）", "焦炭（已折标的五项能量及干全焦产量）"), FORM_COLUMNS.values())
    return ("名单列\n"
            "必填：企业名称\n可选：标准编号、主要产品、所属行业、统计年度、统计期\n"
            f"{PASTE_GUIDANCE}\n\n"
            "业务列（仅文件导入）\n"
            "请使用下列完整表头和单位。XLSX 请先将单元格设为文本再录入；CSV 可直接填十进制文本。"
            "仅在本行标准匹配时预填。通用产量、综合能耗和上报单耗列会被忽略。\n\n"
            + "\n\n".join(label + "\n" + "\n".join(fields) for label, fields in groups))
