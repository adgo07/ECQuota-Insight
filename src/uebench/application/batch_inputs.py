"""批次表单支持的可选原始字段。精确列名同时用于导入与帮助。"""
import re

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


def read_form_inputs(raw, standard_id, pos, info, *, from_file):
    values = {}
    for name, cell in raw.items():
        if name not in NUMERIC_HEADERS:
            continue
        value = getattr(cell, "value", cell)
        if value in (None, ""):
            continue
        reason = ""
        if not from_file:
            reason = "业务数值请通过 XLSX 文本单元格或 CSV 文件导入"
        elif name not in FORM_COLUMNS.get(standard_id, {}):
            reason = "列与本行已识别的标准不匹配"
        elif getattr(cell, "data_type", "s") not in {"s", "inlineStr"} or not isinstance(value, str):
            reason = "须使用文本单元格，计算公式、错误值和数值单元格均跳过"
        elif not _DECIMAL.fullmatch(value.strip()):
            reason = "须填写有限十进制文本"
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
    groups = zip(("选煤", "水泥（仅第 1 条生产线）", "焦炭（已折标五分量及干全焦产量）"), FORM_COLUMNS.values())
    return ("必填列：企业名称。可选：标准编号、主要产品、统计年度、统计期。\n"
            "以下业务列须使用所列完整表头与单位。XLSX 请先设为文本再录入；CSV 可直接填十进制文本。"
            "软件仅在本行标准匹配时带入数据。通用产量、综合能耗及上报单耗请自行核对。\n\n"
            + "\n\n".join(label + "\n" + "\n".join(fields) for label, fields in groups))
