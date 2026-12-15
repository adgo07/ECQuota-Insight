"""试算结果的业务摘要与展示格式。"""

from collections import Counter
from decimal import Decimal, DecimalException, localcontext

from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


def phosphate_note(standard_id, labels):
    if standard_id == "gb-21344-2023" and any(label.startswith(("磷酸一铵", "磷酸二铵")) for label in labels):
        return ("表4、表5脚注 a：采用渣酸生产磷酸一铵或磷酸二铵时，按实际产品综合能耗扣减11%。"
                "试算不自动扣减。请先核定后直接录入单位指标，已扣减的不要重复扣减。")
    return ""


def trial_limits(limits, comparison, criterion):
    operator = {"lte": "≤", "gte": "≥"}.get(comparison, "")
    return "　".join(f"{criterion or str(i) + '级'} {operator}{value}"
                    for i, value in enumerate(limits, 1) if value is not None)


def group_label(rows):
    labels = list(dict.fromkeys(row["label"] for row in rows))
    if len(labels) == 1:
        return labels[0]
    prefix = labels[0].rpartition(" · ")[0]
    if prefix and all(label.startswith(prefix + " · ") for label in labels):
        return prefix + " · " + " / ".join(label.removeprefix(prefix + " · ") for label in labels)
    return " / ".join(labels)


def result_summary(results):
    counts = Counter(item.grade for item in results)
    if len(counts) == 1 and len(results) > 1:
        grade = next(iter(counts))
        verb = "为" if grade in {"1级", "2级", "3级"} else ""
        return f"试算结论：{len(results)} 项指标均{verb}{grade}。"
    summary = "，".join(f"{grade} {count} 项" for grade, count in counts.items())
    return f"试算结论：{summary}。"


def silicon_batches(snapshot, item):
    """只展示原快照已保存的各批数据。"""
    if snapshot.standard_id != "gb-21341-2022" or not (item.row_key or "").startswith("ferrosilicon-"):
        return ()
    detail = item.basic_inputs.get("detail")
    if not isinstance(detail, dict):
        return ()
    rows = detail.get("composition")
    if not isinstance(rows, list) or any(
        not isinstance(row, list) or len(row) != 2 or any(not isinstance(value, str) for value in row)
        for row in rows
    ):
        return ()
    return tuple(map(tuple, rows))


def compact_actual(item):
    """只用于界面和报告正文。完整值仍来自计算快照。"""
    try:
        with localcontext(PROFILE.decimal_context()):
            value = Decimal(item.actual)
            if not value.is_finite():
                return item.actual_text
            if value and (value.adjusted() >= 12 or value.adjusted() <= -5):
                return format(value, ".3e")
            places = 2
            for raw_limit in item.limits:
                if raw_limit is not None and Decimal(0) < abs(value - Decimal(raw_limit)) < Decimal("0.01"):
                    places = 4
                    break
            if value and value.adjusted() < -2:
                places = 4
            return format(value, f",.{places}f")
    except DecimalException:
        return item.actual_text
