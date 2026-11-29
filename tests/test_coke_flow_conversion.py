"""依据原文常数独立给定的热值/焓Golden及界面/保存报告验证。"""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext, ROUND_DOWN
from pathlib import Path
from copy import deepcopy
import pytest
from uebench.domain.coke_flows import CokeFlow, aggregate_flows, COMPONENTS, verified_flow_reference_payload
from uebench.domain.gb21342 import CokeCalculationError, CokeAssessmentInput


def fuel(**changes):
    data=dict(flow_id="fuel-1",component=COMPONENTS[1],energy_id="natural_gas",quantity="1000",unit="m³",
              measured_calorific_value="14653.8",calorific_value_unit="kJ/m³",source="报告期实测低位热值")
    data.update(changes)
    return CokeFlow(**data)


@pytest.mark.parametrize("q,quantity,expected",[("29307.6","1","1"),("14653.8","1000","500"),("0","1000","0")])
def test_independent_q_golden(q,quantity,expected):
    row=aggregate_flows([fuel(measured_calorific_value=q,quantity=quantity)]).rows[0]
    assert row.energy_kgce==D(expected)
    assert row.conversion_trace["denominator_kj_per_kgce"]=="29307.6"
    assert q in row.conversion_trace["expression"]
    assert "收到基" in row.conversion_trace["method"]


def test_independent_h_golden_reference_distinction_and_context():
    h=fuel(energy_id="saturated_steam",quantity="1",unit="t",measured_calorific_value=None,calorific_value_unit=None,
           measured_enthalpy_kj_per_kg="2930.76",pressure_basis="gauge")
    with localcontext() as ctx:
        ctx.prec=3;ctx.rounding=ROUND_DOWN
        assert aggregate_flows([h]).rows[0].energy_kgce==D("100")
    ref=replace(h,measured_enthalpy_kj_per_kg=None,pressure_basis="absolute",pressure_mpa="0.1",temperature_c="99.634")
    assert aggregate_flows([ref]).rows[0].energy_kgce==D("91.3")
    measured=aggregate_flows([replace(h,measured_enthalpy_kj_per_kg="2675.14")]).rows[0]
    assert measured.coefficient != D("0.0913")
    assert measured.conversion_trace["expression"]=="2675.14 / 29307.6"


@pytest.mark.parametrize("changes,match",[
    ({"measured_coefficient":"0.2","coefficient_unit":"kgce/m³"},"同时生效"),
    ({"measured_enthalpy_kj_per_kg":"100"},"同时生效"),
    ({"energy_id":"electricity","unit":"kWh"},"燃料能源"),
    ({"energy_id":"fresh_water","unit":"t"},"燃料能源"),
    ({"calorific_value_unit":"MJ/kg"},"热值单位"),
    ({"unit":"kg"},"不能转换"),
    ({"energy_id":"dry_clean_coal","unit":"kg"},"固定系数"),
    ({"measured_calorific_value":None,"measured_enthalpy_kj_per_kg":"10"},"只适用于蒸汽"),
])
def test_reject_conflicting_channel_wrong_category_and_dimensions(changes,match):
    with pytest.raises(CokeCalculationError,match=match):aggregate_flows([fuel(**changes)])


def test_optional_source_and_parameter_tampering():
    result=aggregate_flows([fuel(source="")]);assert result.rows[0].energy_kgce==500
    assert result.rows[0].coefficient_source == "实测收到基低位热值"
    assert all("来源待补" not in x for x in result.warnings)
    params=deepcopy(verified_flow_reference_payload());params["standard_coal_heat_kj_per_kgce"]="29271.2"
    with pytest.raises(CokeCalculationError,match="参数"):
        aggregate_flows([fuel()],flow_parameters=params)


def test_form_q_h_dimensions_and_row_specific_fields():
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from uebench.ui.coke_preview import CokePreviewPage
    app=QApplication.instance() or QApplication([]);page=CokePreviewPage();form=page.flows_form
    try:
        page.energy_mode.setCurrentIndex(page.energy_mode.findData("flows"))
        page.show()
        table = form.table
        assert table.columnCount() == 14

        def choose(row, col, value):
            combo = table.cellWidget(row, col)
            assert combo.findData(value) >= 0
            combo.setCurrentIndex(combo.findData(value))

        for _ in range(3):
            form.add()
        assert table.isColumnHidden(11) and table.isColumnHidden(13)
        choose(0, 1, "other_fuel")
        choose(1, 1, "superheated_steam")
        choose(1, 9, "enthalpy")
        choose(2, 1, "electricity")
        choose(2, 9, "coefficient")
        choose(2, 3, "MWh")
        choose(2, 5, "kgce/kWh")
        assert table.cellWidget(0, 12).currentData() == "kJ/kg"
        assert table.cellWidget(0, 5) is None and table.cellWidget(1, 12) is None
        assert all(not table.isColumnHidden(col) for col in (4, 5, 11, 12, 13))
        assert table.isColumnHidden(7) and table.isColumnHidden(10)
        assert not table.item(2, 13).flags() & Qt.ItemIsEnabled
        choose(0, 3, "m³")
        assert table.cellWidget(0, 12).currentData() == "kJ/m³"
        table.item(0, 11).setText("14653.8")
        table.item(1, 13).setText("2930.76")
        table.item(2, 4).setText("0.2")
        for row in range(3):
            table.item(row, 2).setText("1")
        flows, _ = form.collect()
        assert flows[0].measured_calorific_value == "14653.8"
        assert flows[1].measured_enthalpy_kj_per_kg == "2930.76"
        assert flows[2].coefficient_unit == "kgce/kWh"

        table.setCurrentCell(1, 13)
        table.editItem(table.item(1, 13))
        app.processEvents()
        editor = table.findChild(QLineEdit)
        assert editor is not None
        editor.selectAll()
        QTest.keyClicks(editor, "bad")
        assert "第 2 行" in editor.accessibleDescription() and "实测热焓" in editor.accessibleDescription()
        assert any("第 2 行" in label.text() for label in form.findChildren(QLabel))
        QTest.keyClick(editor, Qt.Key_Return)
        app.processEvents()
        assert table.item(1, 13).text() == "bad"
        with pytest.raises(CokeCalculationError, match="第 2 行.*实测热焓"):
            form.collect()
        assert (table.currentRow(), table.currentColumn()) == (1, 13)

        choose(1, 9, "steam_table")
        assert table.isColumnHidden(13) and table.item(1, 13).text() == ""
        assert table.cellWidget(1, 10) is not None
        table.cellWidget(1, 10).setCurrentIndex(1)
        flows, _ = form.collect()
        assert flows[1].measured_enthalpy_kj_per_kg is None
        assert flows[1].pressure_mpa and flows[1].temperature_c
        choose(0, 1, "dry_coke")
        assert table.isColumnHidden(11) and table.item(0, 11).text() == ""
        assert table.item(0, 2).text() == ""
    finally:
        page.close()


def test_legacy_optional_source_projection_preserves_snapshot():
    from dataclasses import asdict
    from uebench.application.coke_reporting import coke_flow_report_fields, coke_flow_report_warnings

    saved = asdict(aggregate_flows([fuel(source="")]))
    label = "实测收到基低位热值（来源待补）"
    warning = "实测收到基低位热值来源待补，请保留报告期计量依据。"
    saved["rows"][0]["coefficient_source"] = label
    saved["warnings"] = (*saved["warnings"], warning)
    original = deepcopy(saved)
    fields = coke_flow_report_fields(saved, verified_flow_reference_payload())
    assert any(field.value == "实测收到基低位热值" for field in fields)
    assert all("来源待补" not in field.value for field in fields)
    assert warning not in coke_flow_report_warnings(saved) and coke_flow_report_warnings(saved)
    assert saved == original


def test_saved_report_retains_q_h_without_recalculation(tmp_path,monkeypatch):
    from uebench.application.coke_records import candidate_snapshot,input_payload,calculate_record
    from uebench.application import coke_records
    from uebench.domain.models import StandardDefinition,EvaluationRequest,InputMode
    from uebench.bootstrap import create_context
    from docx import Document
    root=Path(__file__).resolve().parents[1]
    snapshot=candidate_snapshot(StandardDefinition.model_validate_json((root/'data/definitions/gb-21342-2025.json').read_text(encoding='utf-8')))
    flows=aggregate_flows([fuel(quantity="200")],zero_components=[k for k in COMPONENTS if k != COMPONENTS[1]])
    assessment=CokeAssessmentInput(flows.energy_input("1","included_or_not_external"),oven_type="top_charging",heating_fuel="coke_oven_gas",dry_volatile_pct="23",total_moisture_pct="10",oven_age_years="20",quenching_method="dry",conventional_oven=True)
    request=EvaluationRequest(evaluation_date=date(2026,11,18),standard_id=snapshot.id,product_id="top-charging-coke-oven",input_mode=InputMode.DETAIL,inputs={},coke_payload=input_payload(assessment,flow_result=flows),notes="2026年11月（合成数据）")
    result=calculate_record(request,snapshot);context=create_context(tmp_path/'isolated',enforce_standard_library_readiness=False)
    try:
        context.evaluations.save(request,result,snapshot)
        def fail(*args, **kwargs):
            pytest.fail("历史不得调用当前判级、能流归集或公共Engine")
        monkeypatch.setattr(coke_records, 'preview_coke', fail)
        monkeypatch.setattr(coke_records, 'assess_coke', fail)
        monkeypatch.setattr('uebench.domain.coke_flows.aggregate_flows', fail)
        monkeypatch.setattr('uebench.domain.engine.EvaluationEngine.evaluate', fail)
        from uebench.domain.coke_flows import REFERENCES
        monkeypatch.setitem(REFERENCES, 'natural_gas', ('未来改名气体', 'm³', '999', 'future'))
        view=context.application.get_report_view(result.evaluation_id)
        assert '14653.8' in str(view) and '29307.6' in str(view) and '收到基低位热值' in str(view)
        assert '天然气' in str(view) and '未来改名气体' not in str(view)
        path=tmp_path/'q.docx';context.application.export_word_report(result.evaluation_id,path)
        doc=Document(path);content='\n'.join(c.text for t in doc.tables for r in t.rows for c in r.cells)
        assert '14653.8' in content and '29307.6' in content and '报告期实测' in content
    finally:context.database.dispose()

