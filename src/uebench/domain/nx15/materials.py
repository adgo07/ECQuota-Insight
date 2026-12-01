"""Detail inputs for the building-materials candidate evaluations."""

from decimal import Decimal, DecimalException, localcontext

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1

from .reporting_period import covers_year, date_range


_CEMENT_PRODUCTS = {
    "precast-pile", "concrete-pole", "drainage-pipe", "steel-cylinder-pipe",
    "aerated-concrete", "calcium-silicate-board", "precast-lining-segment",
}
_FUSED_CORUNDUM = {
    "brown-fused-alumina", "white-fused-alumina", "sub-white-fused-alumina",
    "dense-fused-alumina",
}
_WALL_MATERIALS = {
    "perforated-masonry", "hollow-masonry", "insulating-masonry", "solid-masonry",
}
_CELLULAR_GLASS = {"glass-external", "glass-internal", "glass-type-ii"}


def detail_options(standard_id, row_key, key):
    if standard_id == "gb-33654-2017" and key == "type_coefficient":
        return [("1.00", "天然石膏（1.00）"), ("0.95", "工业副产石膏（0.95）")]
    return []


def fields(standard_id: str, row_key: str) -> list[tuple[str, str]]:
    if standard_id == "gb-36888-2018" and row_key in {"production", "transport"}:
        energy_label = (
            "已核定且保留两位小数的生产折标总量 Ep（kgce）"
            if row_key == "production" else "已核定的接料至返场全程运输折标总量 Et（kgce）"
        )
        return [
            ("total", energy_label),
            ("normal_output", "常温施工期预拌混凝土产量（m³）"),
            ("winter_output", "冬期施工期预拌混凝土产量（m³）"),
        ]
    if standard_id == "gb-38263-2019" and row_key in _CEMENT_PRODUCTS:
        return [
            ("total", "已核定综合能耗总量 E（kgce，寒冷地区先完成适用冬期煤耗修正）"),
            ("output", "同品种合格产品折算产量（m³）"),
        ]
    if standard_id == "gb-33654-2017" and row_key == "gypsum-plaster":
        return [
            ("heat", "燃煤、燃气、燃油及蒸汽热量合计（kJ）"),
            ("electricity", "生产用电量（kW·h）"),
            ("output", "合格建筑石膏产量（t）"),
            ("type_coefficient", "建筑石膏原料类型（按标准核定）"),
            ("purity_percent", "二水石膏品位（%，92%填92）"),
            ("moisture_percent", "收到基附着水含量（%，3%填3）"),
        ]
    if standard_id == "gb-36892-2018" and row_key in _FUSED_CORUNDUM:
        return [("electricity", "生产工序用电量（kW·h）"), ("output", "合格刚玉块产量（t）")]
    if standard_id == "gb-36892-2018" and row_key == "sintered-corundum":
        return [
            ("natural_gas", "生产工序天然气用量（m³）"),
            ("other_energy", "其他生产工序能源折标总量（kgce）"),
            ("output", "合格刚玉块产量（t）"),
        ]
    if standard_id == "gb-30526-2019" and row_key in _WALL_MATERIALS:
        return [
            ("coal", "燃煤折标量（kgce）"),
            ("electricity", "用电折标量（kgce）"),
            ("gas", "燃气折标量（kgce）"),
            ("oil", "燃油折标量（kgce）"),
            ("output", "合格产品产量（t）"),
            ("hard_material_percent", "需破碎硬质原料占比（%，无则填0）"),
            ("altitude_m", "厂址海拔（m）"),
            ("firing_temperature", "最高烧成温度（℃）"),
        ]
    if standard_id == "gb-30526-2019" and row_key in _CELLULAR_GLASS:
        return [("total", "生产、辅助和附属系统折标总量（kgce）"), ("output", "合格产品产量（t）")]
    return []


def shared_fields(standard_id, group):
    return ("normal_output", "winter_output") if standard_id == "gb-36888-2018" and group == "concrete" else ()


def field_rules(standard_id, row_key, key, kind):
    if kind != "detail":
        return {}
    if key == "output":
        return {"domain": "positive"}
    if key == "purity_percent":
        return {"domain": "positive", "maximum": Decimal(100)}
    if key in {"moisture_percent", "hard_material_percent"}:
        return {"domain": "nonnegative", "maximum": Decimal(100)}
    if standard_id == "gb-36888-2018" and row_key == "production" and key == "total":
        return {"domain": "nonnegative", "decimal_places": 2}
    return {} if key == "altitude_m" else {"domain": "nonnegative"}


def zero_result_warning(standard_id, row_key):
    if standard_id == "gb-36892-2018" and row_key in _FUSED_CORUNDUM:
        return "电熔刚玉的单位产品电耗为0，请核对电熔生产工序用电量是否漏计。"
    return ""


def period_note(standard_id: str, period: str) -> str:
    if standard_id != "gb-36888-2018":
        return ""
    dates = date_range(period)
    if dates and covers_year(*dates):
        return ""
    reason = "统计期不足一年" if dates else "填写的统计期无法核实是否覆盖一年"
    return f"{reason}。GB 36888—2018 第6.2.2条要求考核周期不少于一年，本次结果仅供试算，不能用于该标准的考核。"


def validate_group(standard_id: str, entries: dict) -> None:
    if standard_id != "gb-36888-2018" or not {"production", "transport"} <= entries.keys():
        return
    production = entries["production"].get("detail")
    transport = entries["transport"].get("detail")
    if production is None or transport is None:
        return
    for key, label in fields(standard_id, "production")[1:]:
        try:
            production_output = parse_decimal(production.get(key), field_name=label)
            transport_output = parse_decimal(transport.get(key), field_name=label)
        except (ValueError, TypeError):
            continue
        if production_output != transport_output:
            raise ValueError("生产与运输明细应使用相同的常温施工期和冬期施工期产量")


def _positive_output(output: Decimal) -> Decimal:
    if output <= 0:
        raise ValueError("合格产品产量或折算产量必须大于0")
    return output


def _gypsum_unit_consumption(values: dict[str, Decimal]) -> Decimal:
    coefficient = values["type_coefficient"]
    if coefficient not in {Decimal("1.00"), Decimal("0.95")}:
        raise ValueError("天然石膏的类型系数为1.00，工业副产石膏为0.95")
    purity = values["purity_percent"]
    moisture = values["moisture_percent"]
    if not 0 < purity <= 100:
        raise ValueError("二水石膏品位须大于0%且不超过100%")
    if moisture > 100:
        raise ValueError("收到基附着水含量须为0%至100%")

    total = values["heat"] / Decimal(29308) + Decimal("0.1229") * values["electricity"]
    unit_consumption = total / _positive_output(values["output"])
    if 70 <= purity <= 100 and 1 <= moisture <= 30:
        fractional = [
            name for name, number in (("二水石膏品位", purity), ("收到基附着水含量", moisture))
            if number != number.to_integral_value()
        ]
        if fractional:
            raise ValueError(f"{'、'.join(fractional)}落在附录B范围内的非整数百分数格点，请填写已核定可比综合能耗")
        # All 930 entries of normative Table B.1 match this exact representation.
        table_correction = Decimal("1.34") * (moisture - 3) + Decimal("0.24") * (purity - 92)
        return coefficient * (unit_consumption - table_correction)
    return coefficient * (
        unit_consumption + 134 * (Decimal("0.03") - moisture / 100)
        + 24 * (Decimal("0.92") - purity / 100)
    )


def calculate(standard_id: str, row_key: str, values: dict[str, str]) -> Decimal:
    input_fields = fields(standard_id, row_key)
    if not input_fields:
        raise ValueError("所选标准或产品没有明细核算")
    parsed = {key: parse_decimal(values.get(key), field_name=label) for key, label in input_fields}
    for key, label in input_fields:
        if key != "altitude_m" and parsed[key] < 0:
            raise ValueError(f"{label}不能为负数")

    try:
        with localcontext(ECQUOTA_DECIMAL_FULL_VALUE_V1.decimal_context()):
            if standard_id == "gb-36888-2018":
                total = parsed["total"]
                digits = total.as_tuple()
                if (
                    row_key == "production" and digits.exponent < -2
                    and any(digits.digits[digits.exponent + 2:])
                ):
                    raise ValueError("请填写已按标准核定并保留两位小数的生产折标总量")
                output = parsed["normal_output"] + Decimal("1.1") * parsed["winter_output"]
                if output <= 0:
                    raise ValueError("常温施工期、冬期施工期预拌混凝土产量至少一项须大于0")
                return total / output
            if standard_id == "gb-33654-2017":
                result = _gypsum_unit_consumption(parsed)
                if result < 0:
                    raise ValueError("计算得到负的可比综合能耗，请核对能耗、产量和石膏质量数据")
                return result
            output = _positive_output(parsed["output"])
            if standard_id == "gb-36892-2018":
                if row_key in _FUSED_CORUNDUM:
                    return parsed["electricity"] / output
                total = Decimal("1.2143") * parsed["natural_gas"] + parsed["other_energy"]
                return total / output
            if standard_id == "gb-30526-2019" and row_key in _WALL_MATERIALS:
                if parsed["hard_material_percent"] > 100:
                    raise ValueError("需破碎硬质原料占比必须在0%至100%之间")
                corrections = [
                    label for applies, label in (
                        (parsed["hard_material_percent"] > 0, "需破碎硬质原料占比"),
                        (parsed["altitude_m"] > 1000, "厂址海拔"),
                        (parsed["firing_temperature"] >= 1080, "最高烧成温度"),
                    ) if applies
                ]
                if corrections:
                    raise ValueError(f"墙材工况需要修正（{'、'.join(corrections)}），请填写按标准核定并完成全部适用修正的单位能耗")
                total = parsed["coal"] + parsed["electricity"] + parsed["gas"] + parsed["oil"]
                return total / output
            return parsed["total"] / output
    except DecimalException as exc:
        raise ValueError("输入超出核算数值范围") from exc
