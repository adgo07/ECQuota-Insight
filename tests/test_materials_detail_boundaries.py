"""Drive every mapped boundary in these standards through independent detail inputs."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from uebench.application.industry_benchmark import assess, load_rules, product_groups
from uebench.domain.models import StandardDefinition


ROOT = Path(__file__).resolve().parents[1]
STANDARDS = (
    "36888-2018", "38263-2019", "33654-2017", "36892-2018", "30526-2019",
    "21252-2023", "21340-2019", "30183-2013", "30184-2013", "36891-2018",
    "29450-2012", "30182-2013", "30185-2025", "31825-2024", "32044-2015",
    "32047-2025", "36887-2018", "36890-2018", "40877-2021", "45246-2025", "31823-2021",
)
CRITERION_STANDARDS = {"29450", "30182", "30183", "30184", "32044"}
CRITERIA = {"existing": "限定值", "admission": "准入值", "advanced": "先进值"}


def input_for(code, row, x):
    # Work back from the mapped unit consumption using exact, convenient input totals.
    if code == "36888":
        return dict(total=x*10**8, normal_output=10**8, winter_output=0)
    if code == "38263":
        return dict(total=x*8, output=8)
    if code == "33654":
        return dict(heat=29308*5*x, electricity=0, output=5, type_coefficient=1, purity_percent=92, moisture_percent=3)
    if code == "36892":
        if row == "sintered-corundum":
            return dict(natural_gas=0, other_energy=8*x, output=8)
        return dict(electricity=8*x, output=8)
    if code == "30526":
        if "masonry" in row:
            return dict(coal=2*x, electricity=x, gas=x, oil=x, output=5,
                        hard_material_percent=0, altitude_m=1000, firing_temperature=D("1079.999"))
        return dict(total=x*6, output=6)
    if code == "21252":
        return dict(fuel_heat=D("29307.6")*8*x, purchased_heat=0, electricity=0, output=8)
    if code == "21340":
        if row.startswith("tempered"):
            return dict(electricity=4*x, output=4)
        if row == "cast-stone":
            return dict(fuel=3*x, electricity_ce=x, output=4)
        return dict(main_fuel=D("1.05")*D("1.20")*3*x, other_energy=x,
                    kiln_factor="1.05", fuel_factor="1.20", output=4)
    if code == "30183":
        wool = {f"{kind}_{grade}": 0 for kind in ("bulk", "board", "strip")
                for grade in ("le1_4", "gt1_4to1_6", "gt1_6to1_8", "gt1_8")}
        wool.update(board_gt1_4to1_6=10**8, total=x*10**8)
        return wool
    if code == "30184":
        base = dict(fuel_heat=x*29308, electricity=0)
        if row.startswith("sbs-app"):
            return dict(base, area3=1000, area4=0, area5=0)
        if row.startswith("self-adhesive-carrier"):
            return dict(base, area2=0, area3=1000, area4=0)
        return dict(base, area1_2=0, area1_5=1000, area2=0)
    if code == "36891":
        if row == "sintered-mullite":
            return dict(natural_gas=0, gas_factor="", other_energy=x*8, output=8)
        return dict(electricity=x*8, output=8)
    if code == "29450":
        base = dict(energy=x/100+1, export=1)
        if row.startswith("tank-coarse"):
            return dict(base, fine_le5=0, fine_gt5=0, coarse=10)
        if row.startswith("tank-"):
            return dict(base, fine_le5=2, fine_gt5=7, coarse=0)
        if row.startswith("crucible-yarn"):
            return dict(base, tex_le2_75=0, tex_2_75_to5_5=0, tex_5_5_to11=0, tex_11_to22_5=10,
                        tex_22_5_to33=0, tex_33_to50=0, tex_50_to90=0, tex_gt90=0)
        return dict(base, output=10)
    if code == "30182":
        if row.startswith("friction-electricity"):
            return dict(electricity=4*x, output=4)
        return dict(coal_heat=4*x*29308, oil_heat=0, gas_heat=0, electricity=0, output=4)
    if code == "30185":
        return dict(energy=2*x, output=20000)
    if code == "31825":
        base = dict(electricity=0, heat=0, energy=4*x+20, main_recovery=10, waste_recovery=10, output=4)
        if row.startswith("pulp-"):
            base["moisture"] = 10
            if row not in ("pulp-non-deinked", "pulp-deinked"):
                base.update(energy=4*x+25, alkali_recovery=5)
        return base
    if code == "32044":
        return dict(energy=8*x+3, export=3, output=8)
    if code == "32047":
        return dict(energy=30*x+60, export=60, wort="11;22", plato="8;11")
    if code == "36887" and row == "dmf":
        return dict(energy=40*x, dmf_output="10;20", dmf_concentration="10;20")
    if code == "36890":
        return dict(energy=5*x, electricity=0, output=5)
    if code == "45246" and row == "plywood-full":
        return dict(front_energy=3*x, back_energy=2*x, output=5)
    if code == "31823":
        base = dict(handling=0, aux=8*x, output=8)
        if row == "container":
            return dict(handling=3*x, aux=5*x, output=8, design=16)
        if row == "oil":
            return dict(handling=3*x, aux=4*x, output=8, heating=x, temp=0)
        bulk = dict(base, short=1000, long=1400, cold=0)
        if row == "bulk-share":
            return dict(bulk, share=50, handling=D("0.74")*3*x, aux=5*x)
        if row == "bulk-gantry":
            return dict(bulk, handling=3*x, aux=5*x)
        return dict(bulk, handling=5*x, aux=D("1.5")*x)
    assert code in ("45246", "36887", "40877"), code
    return dict(energy=5*x, output=5)


def additional_conditions(code, row):
    if code == "21340" and row.startswith("auto-flat-"):
        return dict(vehicle_share="90", capacity_use="90", abnormal_days="0", lt1_6="0",
                    **{"1_6to1_8":"0"}, gt1_8to2_1="0", gt2_1to3="0", gt3to4="0", gt4="100",
                    lt0_45="100", **{"0_45to1":"0"}, ge1="0")
    if code == "31825" and row.startswith("paper-"):
        conditions = {"pulp_scope": "分别核算"}
        if row.startswith(("paper-tissue-", "paper-wiping-")):
            conditions["drying"] = "常规干燥"
        if row in {"paper-thermal-carbon", "paper-sublimation-transfer"}:
            conditions["coating"] = "无"
        return conditions
    if code == "36890":
        return dict(decoration="无", body="无", glaze="无")
    if code == "40877" and row.startswith("fiber-"):
        return dict(blowing="甩丝")
    return {}


def expected_grade(code, case):
    expected = case["expected"]
    if code in CRITERION_STANDARDS:
        criterion = CRITERIA[case["row"].rpartition("--")[2]]
        prefix = "未达到" if expected == "超过限额" else "符合"
        return prefix + criterion
    return "未达3级" if expected == "超过限额" else expected + "级"


@pytest.mark.parametrize("version", STANDARDS)
def test_mapped_boundaries_with_native_detail_inputs(version):
    code = version.partition("-")[0]
    source = ROOT / "data" / "definitions" / f"gb-{version}.json"
    standard = StandardDefinition.model_validate_json(source.read_bytes())
    spec, _ = load_rules(standard)
    groups = product_groups(spec)
    row_groups = {row["key"]: group for group, rows in groups.items() for row in rows}
    cases = json.loads((ROOT / "standards" / "mappings" / f"GB{version}" / "cases.json").read_bytes())
    assert set(row_groups) == {case["row"] for case in cases}

    for case in cases:
        row = case["row"]
        group = row_groups[row]
        entries = {other["key"]: {} for other in groups[group]}
        expected = D(case["value"])
        conditions = case.get("conditions") or additional_conditions(code, row)
        detail = input_for(code, row, expected)
        entries[row] = {
            "detail": {key: str(value) for key, value in detail.items()},
            "conditions": conditions,
        }
        result = next(result for result in assess(standard, group, entries).results if result.row_key == row)
        assert result.input_mode == "detail", case
        assert D(result.actual) == expected, case
        assert result.grade == expected_grade(code, case), case
