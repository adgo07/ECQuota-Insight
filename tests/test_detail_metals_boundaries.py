"""用独立转录的表值及明细输入覆盖铝材与炭素的所有指标行。"""

from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
import re

import pytest

from uebench.application.industry_benchmark import assess, load_rules, product_groups
from uebench.domain.models import StandardDefinition

ROOT = Path(__file__).resolve().parents[1]
DELTA = Decimal("0.0000001")
GRADES = ("1级", "2级", "3级", "未达3级")


def _edition(number):
    path = ROOT / "data" / "definitions" / f"gb-{number}.json"
    return StandardDefinition.model_validate_json(path.read_bytes())


def _triple(raw):
    return tuple(map(Decimal, raw.split("/")))


def _breakpoints(limits):
    for index, limit in enumerate(limits):
        yield limit - DELTA, GRADES[index]
        yield limit, GRADES[index]
        yield limit + DELTA, GRADES[index + 1]


def _assert_result(result, actual, grade, limits):
    assert result.input_mode == "detail"
    assert Decimal(result.actual) == actual
    assert result.grade == grade
    assert tuple(map(Decimal, result.limits)) == limits


# 左侧顺序对应候选映射 §5.2 至 §5.6 的原表转录，各行 I 类在 II 类之前。
def _polished(prefix, stages):
    return [f"{prefix}.{stage}" for stage in stages.split()]


def _aluminum_source_limits():
    mapping = ROOT / "standards" / "mappings" / "GB21351-2023" / "标准映射表_V1.0_草稿.md"
    source_tables = defaultdict(list)
    for line in mapping.read_text(encoding="utf-8").splitlines():
        if match := re.match(r"\| T(\d+)-\d+ \|", line):
            cells = line.split("|")
            if not re.fullmatch(r"\d+/\d+/\d+", cells[3].strip()):
                continue
            limits = [_triple(cells[3].strip())]
            if int(match[1]) <= 13 and "/" in cells[4]:
                limits.append(_triple(cells[4].strip()))
            source_tables[int(match[1])].append(limits)

    mills = "plain annealed solution aged"
    casts = "molten-cast molten-homogenized solid-cast solid-homogenized"
    table_keys = {
        2: _polished("slab", casts),
        3: _polished("building-billet", casts) + _polished("other-billet", casts),
        4: _polished("hollow-billet", "cast homogenized"),
        5: _polished("hot-sheet", mills),
        6: _polished("cold-sheet", mills),
        7: _polished("hot-strip", "plain annealed"),
        8: _polished("cold-strip", mills),
        9: _polished("cast-strip", "molten solid"),
        10: [key for grade in ("no-zero", "single-zero", "double-zero")
             for key in _polished(f"foil-{grade}", "plain annealed")],
        11: _polished("extruded-seamless", mills),
        12: _polished("extruded-bar-plate-wire", mills),
        13: _polished("extruded-industrial-profile", mills) + ["extruded-building-profile.plain"],
        14: _polished("drawn-tube.thick", "plain solution aged") + _polished("drawn-tube.thin", "plain solution aged"),
        15: ["cast-rolled-wire"] + _polished("drawn-fastener", "gt10 gt5-le10 le5") +
            _polished("drawn-other", "gt5-le10 gt3-le5 gt1-le3 gt05-le1 gt025-le05 gt010-le025"),
        16: _polished("surface", "anodizing electrophoresis powder paint"),
        17: ["composite"],
        18: _polished("forge-free", "plain annealed aged"),
        19: _polished("forge-die", "plain annealed aged"),
    }
    base = {}
    for table, keys in table_keys.items():
        for key, row in zip(keys, source_tables[table], strict=True):
            for category, limits in zip(("i", "ii"), row):
                code = f"{key}.{category}" if table <= 13 else key
                base[code] = [limits]
    for key, limits in tuple(base.items()):
        if key.startswith("extruded-industrial-profile."):
            base[key.replace("extruded-industrial-profile.", "extruded-seamed.")] = limits

    rows = base.copy()
    for key, limits in base.items():
        if not key.startswith("extruded-"):
            continue
        for coating in ("anodizing", "electrophoresis", "powder", "paint"):
            surface_limits = limits + base[f"surface.{coating}"]
            rows[f"surface-with-substrate.{coating}.{key}"] = surface_limits
            if key.startswith(("extruded-industrial-profile.", "extruded-building-profile.")):
                rows[f"composite-with-substrate.{coating}.{key}"] = surface_limits + base["composite"]
    return rows


ALUMINUM = _aluminum_source_limits()


@pytest.mark.parametrize("key", sorted(ALUMINUM))
def test_aluminum_detail_and_grade_at_each_source_limit(key):
    edition = _edition("21351-2023")
    stage_limits = ALUMINUM[key]
    count, increment = None, (0, 0, 0)
    if key.startswith("forge-free."):
        count, increment = "2", (260, 290, 320)
    elif key.startswith("forge-die."):
        count, increment = "1.5", (150, 165, 185)
    limits = tuple(sum(column) + extra for column, extra in zip(zip(*stage_limits), increment, strict=True))

    for index, limit in enumerate(limits):
        stage_values = [stage[index] for stage in stage_limits]
        stage_values[0] += increment[index]
        for offset, grade in ((-DELTA, GRADES[index]), (Decimal(0), GRADES[index]), (DELTA, GRADES[index + 1])):
            detail = {}
            for stage, value in enumerate(stage_values):
                output = 2 + 2 * stage
                prefix = f"{stage}." if len(stage_values) > 1 else ""
                # 主系统+2+1−1−3 = 主系统−1。各工序使用不同产量。
                main = output * (value + (offset if stage == 0 else 0)) + 1
                inputs = {"main": str(main), "auxiliary": "2", "subsidiary": "1",
                          "export": "1", "heating": "3", "output": str(output)}
                detail.update({prefix + field: amount for field, amount in inputs.items()})
            entry = {"detail": detail}
            if count is not None:
                entry["count"] = count
            result, = assess(edition, key, {key: entry}, confirmed=True).results
            _assert_result(result, limit + offset, grade, limits)


# 原文 GB 25324 表1至表4，印刷页1–2、PDF页3–4。各表脚注按对应等级逐工序相加。
CARBON_ALUMINUM_TABLES = {
    "anode": {"calcination": "190/210/250", "forming": "7/10/20", "baking": "170/180/230", "assembly": "9/11/15"},
    "graphitic-cathode": {"calcination": "230/290/350", "forming-baking-machining": "290/340/400"},
    "graphitized-cathode": {"calcination": "200/300/370", "forming-baking": "220/260/400",
                            "graphitizing-machining": "460/480/660"},
    "paste": {"calcination": "270/290/350", "mixing": "15/18/32"},
}
STAGES = {
    f"{product}.{'.'.join(combo)}": tuple((stage, _triple(table[stage])) for stage in combo)
    for product, table in CARBON_ALUMINUM_TABLES.items()
    for length in range(1, len(table) + 1)
    for combo in combinations(table, length)
}


def _carbon_aluminum_inputs(stage, target, output):
    extra = {}
    if stage == "calcination":
        # 2.5×(1−10%)−2.248 = 0.002 t；×1000×1.5−2 = 1 kgce。
        extra = {"feed": "2.5", "moisture": "10", "discharged": "2.248", "factor": "1.5", "heat": "2"}
    elif "baking" in stage:
        # 挥发分 2 kg；填充料 3 kg；分别乘 1.5 与 1.2，扣余热 5.6，净加 1 kgce。
        extra = {"charged": "3.003", "discharged": "3", "tar": "0.001", "volatile_factor": "1.5",
                 "filler": "0.02", "filler_moisture": "25", "filler_dust": "0.012",
                 "filler_factor": "1.2", "heat": "5.6"}
    return {"main": str(output * target - (3 if extra else 2)), "auxiliary": "2", "output": str(output), **extra}


@pytest.mark.parametrize("key", sorted(STAGES))
def test_carbon_aluminum_detail_and_grade_at_each_source_limit(key):
    edition = _edition("25324-2022")
    stages = STAGES[key]
    limits = tuple(sum(column) for column in zip(*(pair[1] for pair in stages)))
    for index, limit in enumerate(limits):
        for offset, grade in ((-DELTA, GRADES[index]), (Decimal(0), GRADES[index]), (DELTA, GRADES[index + 1])):
            detail = {}
            for i, (stage, stage_limits) in enumerate(stages):
                target = stage_limits[index] + (offset if i == 0 else 0)
                detail.update({f"{i}.{key}": value
                               for key, value in _carbon_aluminum_inputs(stage, target, i + 2).items()})
            result, = assess(edition, key, {key: {"detail": detail}}, confirmed=True).results
            _assert_result(result, limit + offset, grade, limits)


# GB 21370 表1、2，印刷页2、PDF页4。电耗行独立保留 kWh/t。
CARBON_TABLES = {
    "graphite-rp": ("2060/2170/2410", "5630/5800/6440"),
    "graphite-hp": ("2620/2740/3050", "6160/6640/6820"),
    "graphite-uhp": ("3230/3425/3780", "6800/6865/7260"),
    "carbon-electrode-small": ("720/765/895",),
    "carbon-electrode-large": ("1325/1375/1575",),
    "semigraphitic-block": ("1130/1200/1330",),
    "microporous-block": ("1280/1350/1500",),
    "baking-small": ("385/455/530",),
    "baking-medium": ("450/525/610",),
    "baking-large": ("900/1120/1260",),
    "graphitizing-rp": ("1035/1105/1170", "4080/4330/4770"),
    "graphitizing-hp": ("1140/1215/1285", "4480/4765/4970"),
    "graphitizing-uhp": ("1200/1280/1345", "4685/4930/5480"),
}


@pytest.mark.parametrize("key", sorted(CARBON_TABLES))
def test_carbon_detail_and_grade_at_each_source_limit(key):
    edition = _edition("21370-2017")
    cols = tuple(map(_triple, CARBON_TABLES[key]))
    energy_limits = cols[0]
    electricity_limits = cols[-1]
    output = Decimal(5)
    for (energy, grade), (electricity, electric_grade) in zip(
        _breakpoints(energy_limits), _breakpoints(electricity_limits), strict=True
    ):
        if key.startswith("graphitizing-"):
            # 附录B按总产量10 t分摊公共用能，评价品种5 t的独立电量另按0.1折标。
            shared = (energy - electricity * Decimal("0.1")) * 10
            main = {"shared": str(shared), "all_output": "10", "electricity": str(output * electricity),
                    "electricity_factor": "0.1"}
        else:
            main = {"net": str(output * energy)}
        entries = {key: {"detail": {**main, "output": str(output)}}}
        if len(cols) > 1:
            entries[f"{key}-electricity"] = {"detail": {"electricity": str(output * electricity), "output": str(output)}}
        results = {result.row_key: result for result in assess(edition, key, entries, confirmed=True).results}
        _assert_result(results[key], energy, grade, energy_limits)
        if len(cols) > 1:
            _assert_result(results[f"{key}-electricity"], electricity, electric_grade, electricity_limits)


@pytest.mark.parametrize("number, expected", [
    ("21351-2023", set(ALUMINUM)),
    ("25324-2022", set(STAGES)),
    ("21370-2017", {key + suffix for key, cols in CARBON_TABLES.items()
                    for suffix in (("", "-electricity") if len(cols) > 1 else ("",))}),
])
def test_source_boundary_matrix_exercises_every_row(number, expected):
    spec, _ = load_rules(_edition(number))
    assert {row["key"] for rows in product_groups(spec).values() for row in rows} == expected
