"""GB 31823—2021。能耗量以吨标准煤输入，吞吐量以万单位输入。"""
from decimal import Decimal, localcontext

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


def fields(standard_id, key):
    common = [("handling", "装卸生产能耗（tce）"), ("aux", "辅助生产能耗（tce；原油码头扣除管道伴热）")]
    if key == "container":
        return common + [("output", "吞吐量（万TEU）"), ("design", "同期设计通过能力（万TEU）")]
    common.append(("output", "吞吐量（万吨）"))
    if key == "oil":
        return common + [("heating", "管道伴热能耗（tce）"), ("temp", "最冷月平均温度（℃）")]
    common += [("short", "码头前沿至堆场最短运距（m）"), ("long", "码头前沿至堆场最长运距（m）"),
               ("cold", "是否属严寒或寒冷地区")]
    if key == "bulk-share":
        common.append(("share", "卸船量占吞吐量的比例（%，50%填50）"))
    return common


def detail_options(standard_id, row_key, key):
    return [("1", "是"), ("0", "否")] if key == "cold" else []


def shared_fields(standard_id, group):
    return ()


def calculate(standard_id, key, inputs):
    with localcontext(PROFILE.decimal_context()):
        d = {name: parse_decimal(inputs.get(name), field_name=label) for name, label in fields(standard_id, key)}
        if any(v < 0 for k, v in d.items() if k != "temp") or d["output"] <= 0:
            raise ValueError("能耗、运距和比例应为非负数，吞吐量须大于零")
        output = d["output"]
        if key == "container":
            if d["design"] <= 0:
                raise ValueError("设计通过能力须大于零")
            ratio = d["design"] / output
            factor = next((Decimal(f) for top, f in ((2, "1"), (3, "0.95"), (4, "0.9")) if ratio <= top), Decimal("0.85"))
            return (d["handling"] + d["aux"]) * factor / output
        if key == "oil":
            factor = Decimal("0.95") if d["temp"] < 0 else 1
            return (d["handling"] + d["aux"] + d["heating"] * factor) / output
        if d["long"] < d["short"] or d["cold"] not in (0, 1):
            raise ValueError("请核对最长、最短运距并选择气候分区")
        distance = (d["long"] + d["short"]) / 2
        k = next((Decimal(f) for top, f in ((500,"1.1"),(1000,"1.05"),(1500,"1"),(2000,"0.95"),(3000,"0.9")) if distance <= top), Decimal("0.85"))
        g = Decimal("1.3") if key == "bulk-direct" else Decimal(1)
        if key == "bulk-share":
            w = d["share"] / 100
            if w > 1:
                raise ValueError("卸船量占比应在0%至100%之间")
            g = 1 / (Decimal("1.4") * w + Decimal("0.04") if w >= Decimal("0.5") else 1 - Decimal("0.53") * w)
        return (g * k * d["handling"] + d["aux"]) * (Decimal("0.95") if d["cold"] else 1) / output

