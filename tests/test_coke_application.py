"""完整主应用链、真实签包启动对账以及独立开发入口。"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
from contextlib import contextmanager
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from uebench.application.evaluation_support import development_evaluation_scope, supports_formal_evaluation, SUPPORTED_EVALUATION_STANDARD_IDS
from uebench.coke_candidate import isolated_coke_context, prepare_isolated_root, STANDARD_ID
from uebench.ui.main_window import MainWindow
from .test_coke_product import populate


@contextmanager
def application_context(root):
    from uebench.bootstrap import create_context
    from uebench.infrastructure.logging import close_logging
    from uebench.application.self_check import locate_public_key
    from uebench.main import reconcile_standard_package

    context = create_context(root, public_key_path=locate_public_key(), enforce_standard_library_readiness=True)
    try:
        reconcile_standard_package(context)
        context.package_reconciliation.require_formal_evaluation_ready()
        yield context
    finally:
        context.database.dispose()
        close_logging()


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.Ok)
    with tempfile.TemporaryDirectory(prefix="ecq-coke-ui-test-") as directory:
        with application_context(Path(directory)) as context:
            widget = MainWindow(context)
            assert widget.eval_standard.currentData() == "gb-29446-2019"
            assert not widget.eval_standard.isHidden() and widget.eval_standard.isEnabled()
            widget.eval_standard.setCurrentIndex(widget.eval_standard.findData(STANDARD_ID))
            assert widget.current_standard.id == STANDARD_ID
            form = widget.evaluation_editor(STANDARD_ID).form
            populate(form)
            form.fields["object_name"].setText("合成焦炭对象")
            form.fields["period"].setText("2026年10月")
            yield widget
            widget.close()
            app.processEvents()


def test_main_window_real_dispatch_single_save_history_and_word(window, monkeypatch, tmp_path):
    form = window.evaluation_editor(STANDARD_ID).form
    assert window.current_standard.id == STANDARD_ID
    assert window.generic_form_container.isHidden() and window.evaluation_editor("gb-16780-2021").form.isHidden()
    assert not form.isHidden()
    assert window.context.application.formal_evaluation_block_message() is None
    assert SUPPORTED_EVALUATION_STANDARD_IDS == frozenset({"gb-29446-2019", STANDARD_ID, "gb-16780-2021"})
    calls = []
    original = window.context.application.evaluate
    def spy(request):
        calls.append(request)
        return original(request)
    monkeypatch.setattr(window.context.application, "evaluate", spy)
    before = window.context.evaluations.count()
    window.calculate_button.click()
    rid = window.last_result_id
    assert rid and len(calls) == 1 and window.context.evaluations.count() == before+1
    assert not window.calculate_button.isEnabled()
    window.calculate_evaluation()
    assert len(calls) == 1 and window.context.evaluations.count() == before+1
    loaded = window.context.application.get_evaluation(rid)
    assert loaded[0].notes == "2026年10月"
    assert loaded[0].organization_name == "合成焦炭对象"
    assert loaded[1].results[0].grade.value == "LEVEL_1"
    assert "待确定" in form.output.toPlainText()  # 低等级未知不阻断最高等级已确定。
    form.view_record.click()
    assert window.record_detail_page.tabs.count() == 2
    assert "1级" in window.record_detail_page.result_content.toPlainText()
    target = tmp_path/"焦炭主应用.docx"
    names = []
    def dialog(*args, **kwargs):
        names.append(args[2])
        return str(target), "Word"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)
    window.record_detail_page.export_button.click()
    assert target.is_file() and names == ["焦炭能耗对标报告.docx"]
    form.fields["raw_coal_energy_kgce"].setText("113")
    assert window.last_result_id is None and window.calculate_button.isEnabled()
    assert not form.view_record.isEnabled() and not form.export_word.isEnabled()
    assert not form.output.toPlainText() and "数据已修改" in form.notice.text()


def test_mixed_gas_form_saves_full_ratio_and_reopens_original_hours(window, monkeypatch, tmp_path):
    from decimal import localcontext
    from docx import Document
    from uebench.application import coke_records

    form = window.evaluation_editor(STANDARD_ID).form
    fuel = form.choices["heating_fuel"]
    fuel.setCurrentIndex(fuel.findData("mixed_gas"))
    with localcontext() as ambient:
        ambient.prec = 3
        form.fields["mixed_gas_hours"].setText("1.00")
        form.fields["total_heating_hours"].setText("3.00")
        assert form.ratio.isReadOnly()
        assert form.ratio.text() == "33.33333333333333333333333333"
        window.calculate_button.click()
    record_id = window.last_result_id
    assert record_id
    app = window.context.application
    request, result, _ = app.get_evaluation(record_id)
    assert request.coke_payload["heating_hours"] == {"mixed_gas_hours": "1.00", "total_heating_hours": "3.00"}
    assert request.coke_payload["assessment"]["mixed_gas_ratio"] == "0.3333333333333333333333333333"
    assert str(result.results[0].corrected_thresholds["LEVEL_1"]) == "115.1666666666666666666666667"
    assert "混合煤气使用时长：1.00 h" in form.details.toPlainText()

    def no_recompute(*args, **kwargs):
        pytest.fail("历史展示和Word必须读取已保存的时长、比例和评价结果")

    monkeypatch.setattr(coke_records, "mixed_gas_time_ratio", no_recompute)
    monkeypatch.setattr(coke_records, "assess_coke", no_recompute)
    form.view_record.click()
    history = window.record_detail_page.input_content.toPlainText()
    assert "混合煤气使用时长：1.00 h" in history
    assert "总加热时长：3.00 h" in history
    view = app.get_report_view(record_id)
    fields = {field.label: (field.value, field.unit) for field in view.lines[0].inputs}
    assert fields["总加热时长"] == ("3.00", "h")
    assert fields["混合煤气使用时间比例"][0] == "0.3333333333333333333333333333"
    target = tmp_path / "焦炭混合煤气.docx"
    app.export_word_report(record_id, target)
    text = " ".join(cell.text for table in Document(target).tables for row in table.rows for cell in row.cells)
    assert "混合煤气使用时长" in text and "总加热时长" in text and "0.3333333333333333333333333333" in text


@pytest.mark.parametrize("condition", ["partial", "not_applicable"])
def test_partial_and_not_applicable_keep_preview_without_record(window, condition):
    form = window.evaluation_editor(STANDARD_ID).form
    if condition == "partial":
        form.fields["dry_volatile_pct"].clear()
    else:
        form.choices["conventional_oven"].setCurrentIndex(form.choices["conventional_oven"].findData(False))
    before = window.context.evaluations.count()
    window.calculate_button.click()
    assert window.context.evaluations.count() == before and window.last_result_id is None
    assert "尚未生成记录" in form.notice.text()
    assert "实际能耗" in form.output.toPlainText()
    assert ("不完整" if condition == "partial" else "不适用") in form.output.toPlainText()
    assert window.calculate_button.isEnabled() and not form.export_word.isEnabled()


@pytest.mark.parametrize("key,label", [("period","统计期"), ("object_name","对象名称")])
def test_required_product_metadata_errors_are_inline(window, key, label):
    form = window.evaluation_editor(STANDARD_ID).form
    form.fields[key].setText("   ")
    before = window.context.evaluations.count()
    window.calculate_button.click()
    assert label in form.notice.text()
    assert window.last_result_id is None and window.context.evaluations.count() == before
    assert window.calculate_button.isEnabled()


@pytest.mark.parametrize("snapshot_state", ["matching", "stale", "unreadable"])
def test_flow_mode_real_main_application_ignores_hidden_totals_and_syncs_oven(window, monkeypatch, snapshot_state):
    form = window.evaluation_editor(STANDARD_ID).form
    oven = form.choices["oven_type"]
    oven.setCurrentIndex(oven.findData("stamp_charging"))
    assert window.eval_product.currentData() == "stamp-charging-coke-oven"
    assert window._collect_request().product_id == "stamp-charging-coke-oven"
    window.eval_product.setCurrentIndex(window.eval_product.findData("top-charging-coke-oven"))
    assert oven.currentData() == "top_charging"
    form.energy_mode.setCurrentIndex(form.energy_mode.findData("flows"))
    flows = form.flows_form
    flows.add()
    for column,value in ((0,"processing_energy_kgce"),(1,"electricity"),(3,"MWh")):
        combo = flows.table.cellWidget(0,column)
        combo.setCurrentIndex(combo.findData(value))
    flows.table.item(0,2).setText("1")
    for key,box in flows.zeros.items():
        box.setChecked(key != "processing_energy_kgce")
    form.fields["dry_coke_output_t"].setText("2")
    app = window.context.application
    load = app.get_evaluation
    if snapshot_state != "matching":
        window.current_standard = window.current_standard.model_copy(update={
            "corrections": [*window.current_standard.corrections, "合成过期元数据"],
        })
    if snapshot_state == "unreadable":
        def unavailable(_):
            raise IOError("合成读回失败")

        monkeypatch.setattr(app, "get_evaluation", unavailable)
    window.calculate_button.click()
    result = load(window.last_result_id)[1]
    assert str(result.results[0].actual_value) == "61.4500"
    assert form.export_word.isEnabled()
    assert "已生成一条对标记录" in form.notice.text()
    if snapshot_state == "unreadable":
        assert "能流折标依据暂时无法读取" in form.details.toPlainText()
    else:
        assert "1 MWh × (1000 kWh/MWh) × 0.1229 kgce/kWh = 122.9000 kgce" in form.details.toPlainText()


def test_mixed_measured_flows_save_and_export_with_optional_source(window, tmp_path):
    from docx import Document

    form = window.evaluation_editor(STANDARD_ID).form
    form.energy_mode.setCurrentIndex(form.energy_mode.findData("flows"))
    flows = form.flows_form
    for row, (kind, method, unit, quantity, column, value) in enumerate((
        ("electricity", "coefficient", "kWh", "10", 4, "0.2"),
        ("natural_gas", "heat", "m³", "2", 11, "14653.8"),
        ("saturated_steam", "enthalpy", "t", "1", 13, "2930.76"),
    )):
        flows.add()
        for index, key in ((0, "processing_energy_kgce"), (1, kind), (9, method), (3, unit)):
            combo = flows.table.cellWidget(row, index)
            assert combo.findData(key) >= 0
            combo.setCurrentIndex(combo.findData(key))
        flows.table.item(row, 2).setText(quantity)
        flows.table.item(row, column).setText(value)
    flows.table.item(1, 6).setText("天然气报告期检测")
    for key, box in flows.zeros.items():
        box.setChecked(key != "processing_energy_kgce")
    form.fields["dry_coke_output_t"].setText("2")
    window.calculate_button.click()
    request, result, _ = window.context.application.get_evaluation(window.last_result_id)
    assert result.results[0].actual_value == 51.5
    raw_flows = [row["flow"] for row in request.coke_payload["flows"]["rows"]]
    assert [flow["source"] for flow in raw_flows] == ["", "天然气报告期检测", ""]
    assert all("来源待补" not in text for text in (form.output.toPlainText(), form.details.toPlainText()))
    path = tmp_path / "混合能流.docx"
    window.context.application.export_word_report(window.last_result_id, path)
    doc = Document(path)
    content = "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert all(text in content for text in ("实测有效系数", "天然气报告期检测", "实测蒸汽热焓"))
    assert "来源待补" not in content


def test_standard_limits_follow_selected_standard(window):
    standards = window.standard_table
    indicator_table = window.standard_indicator_table
    coal = ("gb-29446-2019", "选煤企业类型", ["炼焦煤", "动力煤"])
    coke = (STANDARD_ID, "焦炭产品类型", ["顶装焦炉焦炭", "捣固焦炉焦炭"])
    for standard_id, header, products in (coal, coke, coal):
        row = next(row for row in range(standards.rowCount())
                   if standards.item(row, 0).data(Qt.ItemDataRole.UserRole) == standard_id)
        standards.selectRow(row)
        assert indicator_table.horizontalHeaderItem(0).text() == header
        assert [indicator_table.item(i, 0).text() for i in range(indicator_table.rowCount())] == products


def test_development_scope_restores_after_exception_and_never_changes_formal_set():
    trial_id = "gb-21252-2023"
    assert not supports_formal_evaluation(trial_id)
    with pytest.raises(RuntimeError):
        with development_evaluation_scope({trial_id}):
            assert supports_formal_evaluation(trial_id)
            assert SUPPORTED_EVALUATION_STANDARD_IDS == frozenset({"gb-29446-2019", STANDARD_ID, "gb-16780-2021"})
            raise RuntimeError("合成异常")
    assert not supports_formal_evaluation(trial_id)


def test_isolation_rejects_unmarked_and_user_data(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="ecq-coke-boundary-") as directory:
        root = Path(directory)
        (root/"unrelated.txt").write_text("keep",encoding="utf-8")
        with pytest.raises(ValueError,match="已标记"):
            prepare_isolated_root(root)
        assert (root/"unrelated.txt").read_text() == "keep"
        protected = root/"user-data"
        monkeypatch.setenv("UEBENCH_DATA_DIR", str(protected))
        with pytest.raises(ValueError,match="正式用户"):
            prepare_isolated_root(protected/"child")


def test_source_smoke_reopens_saved_snapshots_without_calculator(tmp_path, monkeypatch):
    from uebench.coke_candidate import _smoke, _readback
    from uebench.application import coke_records
    with tempfile.TemporaryDirectory(prefix="ecq-coke-reopen-") as directory:
        root = Path(directory)
        result = _smoke(root)
        from uebench.domain import coke_flows
        from uebench.domain.engine import EvaluationEngine
        def forbidden(*args, **kwargs):
            pytest.fail("历史不得重算")
        monkeypatch.setattr(coke_records, "preview_coke", forbidden)
        monkeypatch.setattr(coke_records, "assess_coke", forbidden)
        monkeypatch.setattr(coke_flows, "aggregate_flows", forbidden)
        monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
        reopened = _readback(root)
        assert reopened["snapshots_unchanged"] and reopened["record_id"] == result["record_id"]


def test_transaction_failure_keeps_preview_no_record_and_allows_retry(window, monkeypatch, caplog):
    context = window.context
    before = context.evaluations.count()
    audit_before = context.audit.list_recent()
    original = context.audit.append
    def fail(*args, **kwargs):
        original(*args, **kwargs)  # 连已加入事务的审计行也必须回滚。
        raise RuntimeError("合成审计失败，技术细节不得显示给用户")
    monkeypatch.setattr(context.audit, "append", fail)
    window.calculate_button.click()
    assert context.evaluations.count() == before and window.last_result_id is None
    assert context.audit.list_recent() == audit_before
    form = window.evaluation_editor(STANDARD_ID).form
    assert "保存失败，未生成记录，可重试" in form.notice.text()
    assert "技术细节" not in form.notice.text() and "已生成一条" not in form.notice.text()
    assert "实际能耗" in form.output.toPlainText() and "111" in form.output.toPlainText()
    assert "1级" in form.output.toPlainText() and form.details.toPlainText()
    assert form.result is not None
    assert "保留本次计算预览" in caplog.text and "合成审计失败" in caplog.text
    assert window.calculate_button.isEnabled()
    assert not form.export_word.isEnabled() and not form.view_record.isEnabled()
    monkeypatch.setattr(context.audit, "append", original)
    window.calculate_button.click()
    assert window.last_result_id and context.evaluations.count() == before+1
    assert len(context.audit.list_recent()) == len(audit_before)+1
    window.calculate_evaluation()
    assert context.evaluations.count() == before+1


def test_application_save_error_retains_cause_and_single_computed_preview(window, monkeypatch):
    from uebench.application.coke_records import CokeRecordSaveError
    from uebench.application import coke_records
    context = window.context
    request = window.evaluation_editor(STANDARD_ID).collect_request(window._selection_mode())
    failure = RuntimeError("合成保存异常")
    computed = []
    original = coke_records.assess_coke
    def calculate(*args, **kwargs):
        result = original(*args, **kwargs)
        computed.append(result)
        return result
    def save_fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(coke_records, "assess_coke", calculate)
    monkeypatch.setattr(context.evaluations, "save", save_fail)
    before = context.evaluations.count()
    with pytest.raises(CokeRecordSaveError) as caught:
        context.application.evaluate(request)
    assert caught.value.__cause__ is failure and len(computed) == 1
    preview = caught.value.preview_result
    assert preview.results[0].grade.value == "LEVEL_1"
    assert preview.coke_payload["assessment"]["energy"]["actual_energy_kgce_per_t"] == "111"
    assert context.evaluations.count() == before


def test_real_readiness_without_reconciliation_blocks_even_development_scope(monkeypatch):
    from uebench.bootstrap import create_context
    from uebench.application.coke_records import candidate_snapshot
    from uebench.domain.models import StandardDefinition
    app = QApplication.instance() or QApplication([])
    base = StandardDefinition.model_validate_json((Path(__file__).resolve().parents[1]/"data/definitions/gb-21342-2025.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="ecq-coke-not-ready-") as directory:
        context = create_context(Path(directory), enforce_standard_library_readiness=True)  # 显式启用，避免conftest隔离默认覆盖。
        with development_evaluation_scope({STANDARD_ID}):
            context.standards.install(candidate_snapshot(base))
            widget = MainWindow(context)
            try:
                assert widget.open_evaluation_for_standard(STANDARD_ID)
                assert not widget.calculate_button.isEnabled()
                assert widget.evaluation_readiness_notice.text()
                assert context.application.formal_evaluation_block_message()
            finally:
                widget.close()
                context.database.dispose()
                from uebench.infrastructure.logging import close_logging
                close_logging()



def test_formal_service_requires_coke_payload(window):
    request = window.evaluation_editor(STANDARD_ID).collect_request(window._selection_mode())
    request.coke_payload = None
    before = window.context.evaluations.count()
    with pytest.raises(ValueError, match="焦炭输入载荷版本"):
        window.context.application.evaluate(request)
    assert window.context.evaluations.count() == before


def test_formal_badge_official_source_and_inferred_heat_unit(window):
    from PySide6.QtWidgets import QStyle, QStyleOptionComboBox
    from uebench.ui.presentation import software_support_text
    assert window.eval_support_label.text() == "正式支持"
    with development_evaluation_scope({STANDARD_ID}):
        assert software_support_text(STANDARD_ID) == "开发验收专用，尚未正式支持"
    assert software_support_text("gb-29446-2019") == "正式支持"
    assert software_support_text("gb-21340-2019") == "可按指标试算"
    assert window.eval_standard_open.isEnabled()
    assert window.eval_standard_open.toolTip() == "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5DB2AFADA4980285095D82F5A23D947A"
    assert window.eval_official_status.text() == "国家标准全文公开系统"
    form = window.evaluation_editor(STANDARD_ID).form
    form.energy_mode.setCurrentIndex(form.energy_mode.findData("flows"))
    form.flows_form.add()
    table = form.flows_form.table
    energy = table.cellWidget(0, 1)
    energy.setCurrentIndex(energy.findData("natural_gas"))
    method = table.cellWidget(0, 9)
    method.setCurrentIndex(method.findData("heat"))
    combo = table.cellWidget(0, 12)
    assert combo.currentText() == "kJ/m³"
    assert window.open_evaluation_for_standard(STANDARD_ID)
    window.show()
    QApplication.processEvents()
    for col in (0, 1, 3, 9, 12):
        combo = table.cellWidget(0, col)
        table.scrollTo(table.model().index(0, col))
        QApplication.processEvents()
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        text_rect = combo.style().subControlRect(
            QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, combo,
        )
        assert combo.fontMetrics().horizontalAdvance(combo.currentText()) <= text_rect.width()
        assert combo.sizeHint().height() <= table.rowHeight(0)
        assert table.horizontalHeader().sectionSizeHint(col) <= table.columnWidth(col)
