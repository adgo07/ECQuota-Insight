"""依据各标准的公式及表列条件手算的明细回归。"""

from decimal import Decimal, localcontext
import json
from pathlib import Path

import pytest

from uebench.domain.nx15 import metals


def test_electrolytic_aluminum_deducts_each_loss_at_declared_precision():
    entry = {"metered": "140000", "output": "10", "dc_total": "1000", "stopped_days": "4",
             "stopped_voltage": "1", "started_cells": "1", "start_voltage": "16", "running_days": "5",
             "external_voltage": "3", "corridor_voltage": "8"}
    # 140,000 × (1 - (4 + 16 + 15 + 40) / 1,000) / 10.
    with localcontext() as ambient:
        ambient.prec = 2
        assert metals.calculate("gb-21346-2022", "liquid-ac", entry) == Decimal("12950")
    with pytest.raises(ValueError, match="30"):
        metals.calculate("gb-21346-2022", "liquid-ac", entry | {"start_voltage": "30.000001"})


def test_alumina_net_condensate_and_additional_energy():
    inputs = {"gross": "4000", "condensate": "40", "condensate_factor": "15", "output": "10"}
    assert metals.calculate("gb-21346-2022", "bayer-process", inputs) == Decimal("340")
    assert metals.calculate("gb-21346-2022", "bayer-comprehensive",
                            inputs | {"additional": "300"}) == Decimal("370")


def test_silicon_strict_reductant_majority_and_net_energy():
    entry = {"main": "25000", "auxiliary": "2200", "subsidiary": "800", "export": "1000",
             "output": "10", "reductant": "50.0001", "total_reductant": "100"}
    assert metals.calculate("gb-21347-2023", "silicon-petcoke-coal", entry) == Decimal("2700")
    with pytest.raises(ValueError, match="大于50%"):
        metals.calculate("gb-21347-2023", "silicon-petcoke-coal", entry | {"reductant": "50"})


def test_composite_aluminum_stages_have_distinct_denominators():
    key = "composite-with-substrate.powder.extruded-building-profile.plain.i"
    inputs = {
        "0.main": "1400", "0.auxiliary": "100", "0.subsidiary": "50", "0.export": "10",
        "0.heating": "40", "0.output": "12",
        "1.main": "650", "1.auxiliary": "10", "1.subsidiary": "0", "1.export": "10",
        "1.heating": "0", "1.output": "10",
        "2.main": "16", "2.auxiliary": "0", "2.subsidiary": "0", "2.export": "0",
        "2.heating": "0", "2.output": "4",
    }
    assert set(inputs) == {key for key, _ in metals.fields("gb-21351-2023", key)}
    assert metals.calculate("gb-21351-2023", key, inputs) == Decimal("194")
    with pytest.raises(ValueError, match="大于零"):
        metals.calculate("gb-21351-2023", key, inputs | {"2.output": "0"})


def test_prebaked_anode_calcination_burnoff_and_assembly_subtotals():
    key = "anode.calcination.assembly"
    inputs = {"0.main": "160", "0.auxiliary": "20", "0.output": "2", "0.feed": "2.5",
              "0.moisture": "10", "0.discharged": "2", "0.factor": "1.2", "0.heat": "100",
              "1.main": "36", "1.auxiliary": "9", "1.output": "5"}
    # (160 + 20 + (2.5 × 0.9 − 2) × 1000 × 1.2 − 100) / 2 + (36 + 9) / 5.
    assert metals.calculate("gb-25324-2022", key, inputs) == Decimal("199")
    with pytest.raises(ValueError, match="不能大于"):
        metals.calculate("gb-25324-2022", key, inputs | {"0.discharged": "2.251"})


def test_prebaked_anode_baking_applies_volatile_filler_and_heat_terms():
    entry = {"0.main": "100", "0.auxiliary": "20", "0.output": "2", "0.charged": "2.3",
             "0.discharged": "2", "0.tar": "0.1", "0.volatile_factor": "1.1", "0.filler": "0.2",
             "0.filler_moisture": "25", "0.filler_dust": "0.05", "0.filler_factor": "1.2",
             "0.heat": "120"}
    assert metals.calculate("gb-25324-2022", "anode.baking", entry) == Decimal("170")


def test_graphitizing_allocation_does_not_affect_process_electricity():
    energy = {"shared": "2151", "all_output": "3", "output": "2",
              "electricity": "8660", "electricity_factor": "0.1"}
    power = {"electricity": "8660", "output": "2"}
    assert metals.calculate("gb-21370-2017", "graphitizing-rp", energy) == Decimal("1150")
    assert metals.calculate("gb-21370-2017", "graphitizing-rp-electricity", power) == Decimal("4330")
    with pytest.raises(ValueError, match="系数必须大于零"):
        metals.calculate("gb-21370-2017", "graphitizing-rp", energy | {"electricity_factor": "0"})
    metals.validate_group("gb-21370-2017", {"graphitizing-rp": {"detail": energy},
                                         "graphitizing-rp-electricity": {"detail": power}})
    with pytest.raises(ValueError, match="石墨化工艺电量"):
        metals.validate_group("gb-21370-2017", {
            "graphitizing-rp": {"detail": energy},
            "graphitizing-rp-electricity": {"detail": power | {"electricity": "8661"}},
        })


def test_same_aluminum_product_metrics_share_output_without_sharing_electricity():
    entries = {
        "liquid-ac": {"detail": {"metered": "140000", "output": "10", "dc_total": "1000", "stopped_days": "4",
                                 "stopped_voltage": "1", "started_cells": "1", "start_voltage": "16",
                                 "running_days": "5", "external_voltage": "3", "corridor_voltage": "8"}},
        "liquid-comprehensive-ac": {"detail": {"output": "10.0", "metered": "136000", "desulfurization": "2500"}},
    }
    assert metals.shared_fields("gb-21346-2022", "liquid") == ("output",)
    assert metals.shared_fields("gb-21346-2022", "bayer") == ("output", "gross", "condensate", "condensate_factor")
    assert metals.shared_fields("gb-21370-2017", "graphitizing-rp") == ("output", "electricity")
    metals.validate_group("gb-21346-2022", entries)
    entries["liquid-comprehensive-ac"]["detail"]["output"] = "11"
    with pytest.raises(ValueError, match="合格产量"):
        metals.validate_group("gb-21346-2022", entries)
    entries["liquid-comprehensive-ac"]["detail"]["metered"] = "wrong"
    metals.validate_group("gb-21346-2022", entries)


def test_gb21351_undefined_classes_are_excluded_from_combinations():
    path = Path(__file__).resolve().parents[1] / "data/definitions/candidates/gb-21351-2023.json"
    definitions = json.loads(path.read_text(encoding="utf-8"))
    limits = {row["key"]: row["limits"] for row in definitions["rows"]}
    assert "slab.molten-cast.ii" not in limits
    assert "foil-single-zero.annealed.ii" not in limits
    assert "extruded-building-profile.plain.ii" not in limits
    assert "surface-with-substrate.powder.extruded-building-profile.plain.ii" not in limits
    assert "composite-with-substrate.powder.extruded-building-profile.plain.ii" not in limits
    assert limits["surface-with-substrate.powder.extruded-building-profile.plain.i"] == ["155", "190", "240"]
    assert limits["composite-with-substrate.powder.extruded-building-profile.plain.i"] == ["158", "194", "245"]
