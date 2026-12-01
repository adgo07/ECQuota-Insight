from decimal import Decimal, localcontext
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from uebench.application.industry_benchmark import assess
from uebench.domain.basic_parameters import evaluate_basic_recipe
from uebench.domain.industry_basic_recipes import special_recipe
from uebench.domain.models import StandardDefinition
from uebench.domain.nx15.construction_products import share_conditions, share_groups
from uebench.domain.trial_basic_inputs import basic_recipe


def _evaluate(sid, row, key, rows, sources=None, kind="detail"):
    recipe = special_recipe(f"gb-{sid}", row, kind, key)
    return evaluate_basic_recipe(recipe, rows, source_value=sources.get if sources else None)


def test_energy_subtotal_uses_edition_and_metric_keys_instead_of_display_labels():
    label = "输入能源合计（演示单位）"
    assert basic_recipe("gb-30251-2024", "ethylene", "detail", "energy", label).output_unit == "kgoe"
    assert basic_recipe("gb-30251-2024", "pta", "detail", "energy", label).output_unit == "kgce"
    assert basic_recipe("gb-29450-2012", "pool-e-fine", "detail", "energy", label).output_unit == "tce"
    assert basic_recipe("gb-25324-2022", "roasting", "detail", "2.main", label).output_unit == "kgce"
    assert basic_recipe("gb-25324-2022", "roasting", "detail", "2.output", label) is None


def test_folded_production_and_shared_denominator():
    assert _evaluate("21344-2023", "ammonia-natural-gas", "nitrogen",
                     [["15", "40"], ["32.5", "30"]]) == Decimal("15.75")
    assert _evaluate("29141-2024", "acetic-acid", "acetic_equivalent",
                     [["75", "100"], ["25", "98"]]) == Decimal("99.5")
    assert _evaluate("21344-2023", "urea-coal", "agreed", [["22", "46.5"], ["46", "40"]]) == 62
    assert _evaluate("29145-2023", "roast-rotary", "output", [["48", "60"]]) == 60
    assert _evaluate("31823-2021", "bulk-share", "share", [["50", "1"]], {"output": "100"}) == 50


def test_concentrate_requires_exact_match_without_context_rounding():
    assert _evaluate("29145-2023", "white-tungsten", "concentration_ratio", [["3100", "10"]]) == 310
    with localcontext() as ambient:
        ambient.prec = 4
        with pytest.raises(ValueError, match="未精确命中"):
            _evaluate("29145-2023", "white-tungsten", "concentration_ratio",
                      [["3100.000000000000000000000000000000001", "10"]])


def test_refinery_uses_distinct_throughput_and_product_baselines():
    recipe = special_recipe("gb-30251-2024", "refinery", "detail", "weighted_units")
    options = {label: key for key, label in recipe.inputs[0].choices}
    dcc = options["催化裂解（DCC），干气与液化气收率＞40%，吸收稳定运行，无汽油回炼〔处理量〕"]
    assert evaluate_basic_recipe(recipe, [
        [options["常减压蒸馏（含轻重石脑油分离）〔处理量〕"], "1000", ""],
        [options["气体制氢（含氢气提纯）〔产氢量〕"], "2", ""],
        [options["硫黄回收，硫黄年产量15 kt及以上〔硫黄产量〕"], "20", ""],
        [dcc, "10", "54"],
    ]) == 1362
    with pytest.raises(ValueError, match="须大于40%"):
        evaluate_basic_recipe(recipe, [[dcc, "10", "40"]])


def test_refinery_coefficients_are_stable_on_first_import():
    script = textwrap.dedent("""
        import sys
        from decimal import Decimal, ROUND_UP, localcontext

        sys.path.insert(0, sys.argv[1])
        with localcontext() as ambient:
            ambient.prec = 2
            ambient.rounding = ROUND_UP
            from uebench.domain.basic_parameters import evaluate_basic_recipe
            from uebench.domain.refinery_basic_inputs import REFINERY_UNITS

            choices = {label: key for key, label in REFINERY_UNITS.inputs[0].choices}
            distillation = "润滑油型常减压蒸馏（含轻重石脑油分离）〔处理量〕"
            cracking = "重油催化裂化，无吸收稳定或未开启，有汽油回炼〔处理量〕"
            assert evaluate_basic_recipe(REFINERY_UNITS, [[choices[distillation], "1", ""]]) == Decimal("1.15")
            assert evaluate_basic_recipe(REFINERY_UNITS, [[choices[cracking], "1", ""]]) == Decimal("5.45")
            assert ambient.prec == 2 and ambient.rounding == ROUND_UP
    """)
    src = Path(__file__).resolve().parents[1] / "src"
    completed = subprocess.run([sys.executable, "-c", script, str(src)], capture_output=True, timeout=30)
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")


def test_gold_uses_band_and_linear_interpolation_only_where_specified():
    # 表C.3大矿900 m为0.30。表C.4泵压0.15，C.5 150万m³/a对应0.18，
    # C.6 750 m/万t对应0.075，C.7采暖5个月为0.16。
    assert _evaluate("32032-2024", "mining-underground-large", "factor_sum",
                     [["900", ".15", "150", "750", "5"]]) == Decimal(".865")
    assert _evaluate("32032-2024", "processing-concentrate-roasting", "factor_sum",
                     [[".75", ".15"]]) == Decimal(".90")


@pytest.mark.parametrize(("row", "before", "upper", "expected"), [
    # 表C.2、C.3、C.6、D.1、D.5的最高档分别写明上界为严格小于。
    ("mining-open", ["0", "4.9", "0"], ["0", "5", "0"], ".39"),
    ("mining-underground-large", ["2399", "0", "0", "0", "0"], ["2400", "0", "0", "0", "0"], "1.58"),
    ("mining-underground-large", ["0", "0", "0", "9900", "0"], ["0", "0", "0", "10000", "0"], "1.04"),
    ("processing-flotation", ["94", "0", "0"], ["95", "0", "0"], ".43"),
    ("processing-ore-cyanide", ["98.1", "0", "0"], ["99", "0", "0"], ".24"),
    ("processing-concentrate-cyanide", ["98.25", "0", "0", "0"], ["99", "0", "0", "0"], ".19"),
    ("processing-bio-oxidation", ["0", "39.2", "0"], ["0", "40", "0"], ".29"),
])
def test_gold_rejects_open_upper_bound(row, before, upper, expected):
    assert _evaluate("32032-2024", row, "factor_sum", [before]) == Decimal(expected)
    with pytest.raises(ValueError, match="超出"):
        _evaluate("32032-2024", row, "factor_sum", [upper])


def test_gold_takes_explicit_next_band_at_inclusive_boundary():
    assert _evaluate("32032-2024", "processing-heap-leach", "factor_sum", [["14.1", "0"]]) == Decimal(".02")
    assert _evaluate("32032-2024", "processing-heap-leach", "factor_sum", [["15", "0"]]) == 0
    assert _evaluate("32032-2024", "mining-underground-large", "factor_sum",
                     [["0", "0", "499", "0", "0"]]) == Decimal(".5988")
    assert _evaluate("32032-2024", "mining-underground-large", "factor_sum",
                     [["0", "0", "500", "0", "0"]]) == Decimal(".62")


def _standard(sid):
    return StandardDefinition.model_validate_json(
        (Path(__file__).resolve().parents[1] / "data" / "definitions" / f"{sid}.json").read_bytes()
    )


def test_ceramic_assessment_reuses_total_and_preserves_each_input():
    sid, key = "gb-21252-2023", "ceramic-board"
    _, bands = share_groups(sid, key)["陶瓷厚度"]
    quantities = {"陶瓷厚度": {name: "1" if i < 3 else "0" for i, (name, _, _) in enumerate(bands)}}
    entry = {"detail": {"fuel_heat": "29307.6", "purchased_heat": "0", "electricity": "0"},
             "share_quantities": quantities}
    row = assess(_standard(sid), key, {key: entry}).results[0]
    assert row.actual == "0.3333333333333333333333333333"
    assert row.inputs["陶瓷厚度合格品总产量（m²）"] == "3"
    assert row.inputs["15 mm≤厚度＜18 mm的合格品产量（m²）"] == "1"
    entry["detail"]["output"] = "4"
    with pytest.raises(ValueError, match="各档合格品总产量须与同期明细"):
        assess(_standard(sid), key, {key: entry})


def test_glass_rejects_different_totals_and_mixed_share_modes():
    sid, key = "gb-21340-2019", "auto-flat-one"
    quantities = {
        name: {band: "1" for band, _, _ in bands} for name, (_, bands) in share_groups(sid, key).items()
    }
    with pytest.raises(ValueError, match="厚度档与含铁量档"):
        share_conditions(sid, key, {}, quantities)
    with pytest.raises(ValueError, match="选择一种方式"):
        share_conditions(sid, key, {"lt1_6": "20"}, quantities)
