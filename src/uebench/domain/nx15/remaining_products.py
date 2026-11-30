"""建材与轻工候选标准的统计量换算和限额修正。"""

from datetime import date
from decimal import Decimal, DecimalException, localcontext

from uebench.domain import gb30185
from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE

from .reporting_period import date_range


GLASS = "gb-29450-2012"
FRICTION = "gb-30182-2013"
ALUMINUM = gb30185.STANDARD_ID
PAPER = "gb-31825-2024"
SUGAR = "gb-32044-2015"
BEER = "gb-32047-2025"
LEATHER = "gb-36887-2018"
CERAMICS = "gb-36890-2018"
FIBER = "gb-40877-2021"
PANELS = "gb-45246-2025"

_ENERGY = ("energy", "按所选统计边界归集的能源折标合计（kgce）")
_INPUT = ("energy", "按所选统计边界归集的输入能源和耗能工质折标合计（kgce）")
_EXPORT = ("export", "符合标准扣除条件的对外输出能源折标合计（kgce，无则填0）")
_ELECTRICITY = ("electricity", "报告期统计边界内的用电量（kW·h）")
_MASS = ("output", "报告期内合格产品产量（t）")
_VOLUME = ("output", "报告期内本核算工序的合格产量（m³）")
_FINE = (
    ("fine_le5", "直径≤5 μm的合格细纱产量（t，无则填0）"),
    ("fine_gt5", "直径＞5 μm且≤9 μm的合格细纱产量（t，无则填0）"),
    ("coarse", "直径＞9 μm的合格粗纱产量（t，无则填0）"),
)
_TEX = (
    ("tex_le2_75", "≤2.75", "9.5"),
    ("tex_2_75_to5_5", "＞2.75且≤5.5", "5"),
    ("tex_5_5_to11", "＞5.5且≤11", "2.5"),
    ("tex_11_to22_5", "＞11且≤22.5", "1"),
    ("tex_22_5_to33", "＞22.5且≤33", "0.9"),
    ("tex_33_to50", "＞33且≤50", "0.7"),
    ("tex_50_to90", "＞50且≤90", "0.6"),
    ("tex_gt90", "＞90", "0.5"),
)
_DRYING = {"常规干燥": 0, "热风穿透干燥（TAD）": 320, "类热风穿透干燥（如QRT、eTAD）": 100}
_PULP_ADDITIONS = {"分别核算": (0, 0, 0), "合并未脱墨废纸浆": (40, 55, 70), "合并脱墨废纸浆": (100, 120, 140)}
_WASTE_PULP = {"pulp-non-deinked", "pulp-deinked"}
_YES_NO = ("无", "有")
_SERIES = {"wort", "plato", "dmf_output", "dmf_concentration"}
_PAPER_ENERGY = (
    _ELECTRICITY,
    ("heat", "报告期消耗的热力（MJ，蒸汽按质量乘对应热焓）"),
    ("energy", "除上列电、热外的能源及耗能工质已核定折标量（kgce）"),
    ("main_recovery", "按条款扣除的主要生产系统实际回收余热折标量（kgce，无则填0）"),
    ("waste_recovery", "归本系统扣除的自产废弃物供能折标量（kgce，无则填0）"),
)


def _has_drying(key):
    return key.startswith(("paper-tissue-", "paper-wiping-"))


def _has_paper_coating(key):
    return key in {"paper-thermal-carbon", "paper-sublimation-transfer"}


def context_fields(standard_id, row_key):
    fields = []
    if standard_id == PAPER and row_key.startswith("paper-"):
        fields.append(("pulp_scope", "废纸浆与造纸系统核算范围"))
        if _has_drying(row_key):
            fields.append(("drying", "纸机干燥工艺"))
        if _has_paper_coating(row_key):
            fields.append(("coating", "同时生产相应成纸"))
    if standard_id == CERAMICS:
        fields.extend([
            ("decoration", "是否有烤花或电镀工序"),
            ("body", "坯料外购情况"),
            ("glaze", "釉料外购情况"),
        ])
    if standard_id == FIBER and row_key.startswith("fiber-"):
        fields.append(("blowing", "纤维生产工艺"))
    return fields


def context_options(standard_id, row_key, key):
    if key == "drying":
        choices = _DRYING
    elif key == "pulp_scope":
        choices = _PULP_ADDITIONS
        if row_key == "paper-newsprint":
            choices = ("分别核算", "合并脱墨废纸浆")
    elif key == "blowing":
        choices = ("甩丝", "喷吹")
    elif key in {"body", "glaze"}:
        return [("无", "无外购"), ("有", "全部外购"), ("部分外购", "部分外购")]
    else:
        choices = _YES_NO
    return [(choice, choice) for choice in choices]


def evaluated_limits(standard_id, row_key, limits, conditions):
    fields = context_fields(standard_id, row_key)
    if not fields:
        return list(limits)
    values = {}
    for key, label in fields:
        value = conditions.get(key)
        if value not in dict(context_options(standard_id, row_key, key)):
            raise ValueError(f"请选择{label}")
        values[key] = value
    adjustment = (0, 0, 0)
    if standard_id == PAPER:
        adjustment = _PULP_ADDITIONS[values["pulp_scope"]]
        addition = _DRYING.get(values.get("drying"), 0)
        if values.get("coating") == "有":
            addition += 200
        adjustment = tuple(limit + addition for limit in adjustment)
    elif standard_id == CERAMICS:
        partial = [label for key, label in (("body", "坯料"), ("glaze", "釉料")) if values[key] == "部分外购"]
        if partial:
            raise ValueError(f"原文未规定{'、'.join(partial)}部分外购的修正额，暂不能判定")
        count = sum(values[key] == "有" for key in ("body", "glaze"))
        decoration = (105, 130, 150) if values["decoration"] == "有" else (0, 0, 0)
        adjustment = tuple(a - count * b for a, b in zip(decoration, (25, 30, 35), strict=True))
    elif values["blowing"] == "喷吹":
        adjustment = (60, 60, 60)
    with localcontext(PROFILE.decimal_context()):
        return [
            None if limit is None else Decimal(limit) + add
            for limit, add in zip(limits, adjustment, strict=True)
        ]


def _product(row_key):
    return row_key.partition("--")[0]


def fields(standard_id, row_key):
    if standard_id == ALUMINUM:
        return gb30185.fields(standard_id, row_key)
    key = _product(row_key)
    if standard_id == GLASS:
        if key.startswith("tank-"):
            output = _FINE
        elif key == "crucible-yarn":
            output = [(name, f"公称线密度{label} tex的合格产量（t，无则填0）") for name, label, _ in _TEX]
        else:
            output = [_MASS]
        return [("energy", "按品种或工序归集的输入折标量（tce）"),
                ("export", "该品种或工序对外输出能源折标量（tce，无则填0）"), *output]
    if standard_id == FRICTION:
        if key == "friction-electricity":
            return [_ELECTRICITY, _MASS]
        return [
            ("coal_heat", "煤耗量乘低位热值后的总热量（kJ，无则填0）"),
            ("oil_heat", "油耗量乘低位热值后的总热量（kJ，无则填0）"),
            ("gas_heat", "气耗量乘同基准低位热值后的总热量（kJ，无则填0）"),
            _ELECTRICITY, _MASS,
        ]
    if standard_id == PAPER:
        if key.startswith("pulp-"):
            alkali = [] if key in _WASTE_PULP else [
                ("alkali_recovery", "按条款归本浆种扣除的碱回收供能折标量（kgce，无则填0）"),
            ]
            return [
                *_PAPER_ENERGY, *alkali,
                ("output", "报告期合格浆计量质量（t）"),
                ("moisture", "计量质量对应的水分（%，10%填10）"),
            ]
        return [*_PAPER_ENERGY, _MASS]
    if standard_id == SUGAR:
        return [_INPUT, _EXPORT, ("output", "按GB/T 9289核定的等折一级白砂糖产量（t）")]
    if standard_id == BEER:
        return [
            _INPUT, _EXPORT,
            ("wort", "各品种实际冷麦汁量（kL，多项用分号隔开）"),
            ("plato", "相同顺序的各品种工艺原麦汁浓度（°P，多项用分号隔开）"),
        ]
    if standard_id == LEATHER:
        if key == "dmf":
            return [
                _ENERGY,
                ("dmf_output", "各废液浓度对应的合格回收DMF产量（t，多项用分号隔开）"),
                ("dmf_concentration", "相同顺序的原废液DMF质量分数（%，多项用分号隔开）"),
            ]
        if key.endswith("-joint"):
            return [("energy", "合成革生产与DMF回收合并折标量（kgce）"), _MASS]
        return [_ENERGY, _MASS]
    if standard_id == CERAMICS:
        return [("energy", "煤、油、气按对应折标系数归集的合计量（kgce）"), _ELECTRICITY, _MASS]
    if standard_id == FIBER:
        return [_INPUT, _MASS]
    if standard_id == PANELS:
        if key == "plywood-full":
            return [
                ("front_energy", "报告期胶合板前段工序折标量（kgce）"),
                ("back_energy", "报告期胶合板后段工序折标量（kgce）"),
                ("output", "报告期最终合格胶合板产量（m³）"),
            ]
        return [_ENERGY, _VOLUME]
    return []


def shared_fields(standard_id, group):
    return ("electricity", "output") if standard_id == FRICTION and group.startswith("friction--") else ()


def period_note(standard_id, period):
    if standard_id != FIBER:
        return ""
    dates = date_range(period)
    if dates:
        start, end = dates
        if start == date(start.year, 1, 1) and end == date(start.year, 12, 31):
            return ""
    return (
        "GB 40877—2021 第6.1条要求按自然年统计。"
        "当前统计期无法确认覆盖一个完整自然年，结果仅供试算，不能用于该标准的考核。"
    )


def detail_series(standard_id, row_key, key):
    return (standard_id == BEER and key in {"wort", "plato"}) or (
        standard_id == LEATHER and row_key == "dmf" and key in {"dmf_output", "dmf_concentration"}
    )


def _validate_pulp_moisture(value):
    if not 0 <= value < 100:
        raise ValueError("纸浆水分须大于或等于0%且低于100%")


def _validate_pulp_moisture_text(raw):
    _validate_pulp_moisture(parse_decimal(raw, field_name="纸浆水分"))


def field_rules(standard_id, row_key, key, kind):
    if kind != "detail":
        return {}
    if key == "output":
        return {"domain": "positive"}
    if key in {"plato", "dmf_concentration"}:
        return {"domain": "positive", "maximum": Decimal(100)}
    if key == "moisture":
        return {"validate_text": _validate_pulp_moisture_text}
    return {"domain": "nonnegative"}


def validate_group(standard_id, entries):
    if standard_id != FRICTION:
        return
    detail = [entry["detail"] for entry in entries.values() if entry.get("detail") is not None]
    if len(detail) == 2:
        for key, label in (_ELECTRICITY, _MASS):
            if parse_decimal(detail[0].get(key), field_name=label) != parse_decimal(detail[1].get(key), field_name=label):
                raise ValueError("摩擦材料的综合能耗与电耗须使用相同的用电量和合格产量")


def _nonnegative(raw, label):
    value = parse_decimal(raw, field_name=label)
    if value < 0:
        raise ValueError(f"{label}不能为负数")
    return value


def _series(raw, label):
    if not isinstance(raw, str):
        raise ValueError(f"请填写{label}")
    return [
        _nonnegative(item, f"{label}第{index}项")
        for index, item in enumerate(raw.replace("；", ";").split(";"), 1)
    ]


def _divide(total, output):
    if output <= 0:
        raise ValueError("合格产品实际产量或折算产量必须大于0")
    if total < 0:
        raise ValueError("可扣除用能不能高于归集用能")
    return total / output


def _glass_output(key, values):
    if key == "crucible-yarn":
        return sum(values[name] * Decimal(factor) for name, _, factor in _TEX)
    if not key.startswith("tank-"):
        return values["output"]
    fine = values["fine_le5"] + values["fine_gt5"]
    coarse = values["coarse"]
    if not (fine or coarse):
        raise ValueError("各直径档的玻璃纤维合格产量至少一项须大于0")
    if fine == coarse and fine:
        raise ValueError("粗、细纱产量相同，原文未规定主体产量分档")
    if (key == "tank-fine" and fine <= coarse) or (key == "tank-coarse" and coarse <= fine):
        raise ValueError("实际纱种或主体产量与所选工艺不符")
    if not coarse:
        return values["fine_gt5"] + values["fine_le5"] * Decimal("1.5")
    if not fine:
        return coarse
    ratio = Decimal("1.4")
    return (coarse + fine * ratio) if coarse > fine else (fine + coarse / ratio)


def _friction_value(key, values):
    electricity = values["electricity"]
    if key == "friction-electricity":
        return _divide(electricity, values["output"])
    total = (
        values["coal_heat"] / 29308
        + values["oil_heat"] * Decimal("1.4286") / 41868
        + values["gas_heat"] * Decimal("1.2143") / 35588
        + electricity * Decimal("0.1229")
    )
    return _divide(total, values["output"])


def _paper_value(key, values):
    total = (
        values["energy"] + values["heat"] * Decimal("0.03412")
        + values["electricity"] * Decimal("0.1229")
        - values["main_recovery"] - values["waste_recovery"]
    )
    output = values["output"]
    if key.startswith("pulp-"):
        _validate_pulp_moisture(values["moisture"])
        output = output * (100 - values["moisture"]) / 90
        total -= values.get("alkali_recovery", 0)
    return _divide(total, output)


def _matching_series(amounts, concentrations, amount_label, concentration_label):
    if len(amounts) != len(concentrations):
        raise ValueError(f"{amount_label}与{concentration_label}的项目数须相同，并按相同顺序填写")
    if not any(amounts):
        raise ValueError(f"{amount_label}至少一项须大于0")
    for index, concentration in enumerate(concentrations, 1):
        if not 0 < concentration <= 100:
            raise ValueError(f"{concentration_label}第{index}项须大于0且不超过100")
    return zip(amounts, concentrations, strict=True)


def calculate(standard_id, row_key, data):
    if standard_id == ALUMINUM:
        return gb30185.calculate(standard_id, row_key, data)
    input_fields = fields(standard_id, row_key)
    if not input_fields:
        raise ValueError("所选产品没有明细核算")
    values = {
        key: (_series(data.get(key), label) if key in _SERIES else _nonnegative(data.get(key), label))
        for key, label in input_fields
    }
    key = _product(row_key)
    try:
        with localcontext(PROFILE.decimal_context()):
            if standard_id == GLASS:
                return _divide(1000 * (values["energy"] - values["export"]), _glass_output(key, values))
            if standard_id == FRICTION:
                return _friction_value(key, values)
            if standard_id == PAPER:
                return _paper_value(key, values)
            if standard_id == SUGAR:
                return _divide(values["energy"] - values["export"], values["output"])
            if standard_id == BEER:
                items = _matching_series(values["wort"], values["plato"], "实际冷麦汁量", "工艺原麦汁浓度")
                standard_volume = sum(volume * plato for volume, plato in items) / Decimal(11)
                return _divide(values["energy"] - values["export"], standard_volume)
            if standard_id == LEATHER and key == "dmf":
                items = _matching_series(
                    values["dmf_output"], values["dmf_concentration"], "合格回收DMF产量", "原废液DMF质量分数"
                )
                return _divide(values["energy"], sum(20 * output / concentration for output, concentration in items))
            if standard_id == CERAMICS:
                return _divide(values["energy"] + values["electricity"] * Decimal("0.1229"), values["output"])
            if standard_id == PANELS and key == "plywood-full":
                return _divide(values["front_energy"] + values["back_energy"], values["output"])
            return _divide(values["energy"], values["output"])
    except DecimalException as exc:
        raise ValueError("输入超出明细核算数值范围") from exc
