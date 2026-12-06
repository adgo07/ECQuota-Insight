"""水泥未开放路径的离屏交互，不能替代原生窗口验收。"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
from PySide6.QtCore import Qt
import pytest

from uebench.ui.main_window import MainWindow
from uebench.domain.gb16780 import DEDUCTIONS
from .test_gb16780_application import cement_context, request, state


@pytest.fixture
def window(cement_context, monkeypatch):
    app = QApplication.instance() or QApplication([])
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *args: None)
    widget = MainWindow(cement_context.desktop)
    form = widget.evaluation_editor("gb-16780-2021").form
    form.load(request())
    form.organization.setText("合成水泥企业")
    form.year.setText("2025")
    yield widget
    widget.close()
    app.processEvents()


def test_cement_detail_page_reuses_shell_and_hides_direct_ui(window):
    assert window.current_standard.id == "gb-16780-2021"
    assert window.input_controls_container.isHidden()
    assert not window.evaluation_editor("gb-16780-2021").form.isHidden()
    assert window.evaluation_editor("gb-29446-2019").form.isHidden()
    assert window._collect_request().input_mode.value == "DETAIL"
    assert window.eval_standard_open.isEnabled()
    assert window.eval_official_status.text() == "国家标准全文公开系统"


def test_four_deductions_blank_placeholder_and_decimal_text_are_preserved(window):
    line = window.evaluation_editor("gb-16780-2021").form.lines[0]
    for key in DEDUCTIONS:
        line.fields[key].clear()
        assert line.fields[key].placeholderText() == "若已扣除，则不填"
    exact = "2000.0000000000000000000000000001"
    line.fields["cement.production_t"].setText(exact)
    collected = window._collect_request().cement_lines[0]
    assert collected.inputs["cement.production_t"].value == exact
    assert all(key not in collected.inputs for key in DEDUCTIONS)


def test_saved_once_double_signal_no_second_save_and_edit_invalidates(window, cement_context):
    window.calculate_evaluation()
    rid = window.last_result_id
    assert rid and state(cement_context) == (1, 1)
    cement_editor = window.evaluation_editor("gb-16780-2021")
    assert cement_editor.view_record.isEnabled() and cement_editor.export_word.isEnabled()
    assert not window.calculate_button.isEnabled()
    window.calculate_evaluation()
    assert window.last_result_id == rid and state(cement_context) == (1, 1)
    cement_editor.form.lines[0].fields["cement.production_t"].setText("2001")
    assert window.last_result_id is None
    assert window.calculate_button.isEnabled()
    assert not cement_editor.export_word.isEnabled()
    assert "数据已修改" in cement_editor.notice.text()


def test_partial_preview_keeps_complete_indicators_and_no_record(window, cement_context):
    cement_editor = window.evaluation_editor("gb-16780-2021")
    cement_editor.form.lines[0].fuels.table.item(0, 1).setText("")
    window.calculate_evaluation()
    assert state(cement_context) == (0, 0) and window.last_result_id is None
    assert "部分预览" in cement_editor.notice.text()
    text = cement_editor.results.toPlainText()
    assert "57.00" in text and "34.00" in text
    assert not cement_editor.view_record.isEnabled() and not cement_editor.export_word.isEnabled()


def test_mode_switch_does_not_submit_hidden_kiln_data(window, cement_context):
    cement_editor = window.evaluation_editor("gb-16780-2021")
    line = cement_editor.form.lines[0]
    line.mode.setCurrentIndex(line.mode.findData("purchased_clinker_grinding"))
    collected = window._collect_request().cement_lines[0]
    assert set(collected.inputs) == {"cement.production_t", "cement.preparation_electricity_kwh"}
    assert not collected.fuels
    window.calculate_evaluation()
    assert state(cement_context) == (1, 1)
    result_text = cement_editor.results.toPlainText()
    assert "不适用 4 项" in result_text
    assert result_text.splitlines().count("不适用") == 4


def test_readonly_saved_record_two_tabs_and_no_engine(window, monkeypatch, cement_context):
    window.calculate_evaluation()
    rid = window.last_result_id

    def forbidden(*args, **kwargs):
        raise AssertionError("历史展示不能重算")

    monkeypatch.setattr(cement_context.evaluation_service.engine, "evaluate", forbidden)
    window.view_record(rid)
    detail = window.record_detail_page
    assert detail.tabs.count() == 2
    assert detail.tabs.tabText(0) == "基本信息与结果"
    assert detail.tabs.tabText(1) == "输入数据与计算依据"
    assert "生产线" in detail.result_content.toPlainText()
    assert "93.33" in detail.result_content.toPlainText()
    assert "93.32515" in detail.input_content.toPlainText()
    assert "海拔修正系数K" in detail.input_content.toPlainText()
    assert "Issue001" not in detail.input_content.toPlainText()
    assert "Issue003" not in detail.input_content.toPlainText()
    assert detail.export_button.isEnabled()
    assert detail.source_button.text() == "查看标准原文"
    assert detail.source_button.toolTip() == "国家标准全文公开系统"
    assert state(cement_context) == (1, 1)


def test_shared_form_collects_selected_participants_and_raw_fuel(window):
    form = window.evaluation_editor("gb-16780-2021").form
    second = form.lines[0].collect().model_copy(deep=True, update={"line_id": "second", "line_name": "第二线"})
    form.add_line(second)
    form.add_shared()
    shared = form.shared[0]
    for index in range(shared.participants.count()):
        shared.participants.item(index).setCheckState(Qt.CheckState.Checked)
    shared.amount.setText("8000.00000000000000001")
    collected = window._collect_request()
    assert collected.cement_shared_energy[0].line_ids == [form.lines[0].line_id, "second"]
    assert collected.cement_shared_energy[0].amount.value == "8000.00000000000000001"
    shared.target.setCurrentIndex(shared.target.findData("clinker_fuel"))
    shared.fuels.add()
    for col, value in enumerate(("共用燃料", "1000", "29307")):
        shared.fuels.table.item(0, col).setText(value)
    value = window._collect_request().cement_shared_energy[0]
    assert value.amount is None and value.fuels[0].mass_kg == "1000"


def test_add_remove_lines_and_rename_invalidate_result_and_shared_labels(window):
    window.calculate_evaluation()
    cement_editor = window.evaluation_editor("gb-16780-2021")
    form = cement_editor.form
    second = form.add_line()
    assert window.last_result_id is None and not cement_editor.export_word.isEnabled()
    form.add_shared()
    second.name.setText("很长的第二生产线中文名称")
    labels = [form.shared[0].participants.item(i).text() for i in range(form.shared[0].participants.count())]
    assert "很长的第二生产线中文名称" in labels
    form.remove_line(second)
    assert len(form.lines) == 1 and form.shared[0].participants.count() == 1


def test_removing_populated_line_preserves_data_until_confirmed(monkeypatch):
    from uebench.ui.gb16780_form import CementForm

    app = QApplication.instance() or QApplication([])
    form = CementForm()
    line = form.lines[0]
    line.fuels.add()
    form.add_shared()
    form.shared[0].participants.item(0).setCheckState(Qt.CheckState.Checked)
    button = next(button for button in line.findChildren(QPushButton) if button.text() == "移除此线")
    replies = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))

    def question(_parent, _title, text, _buttons, default):
        assert "参与生产线" in text
        assert default == QMessageBox.StandardButton.No
        return next(replies)

    monkeypatch.setattr(QMessageBox, "question", question)
    button.click()
    assert line in form.lines and line.fuels.table.rowCount() == 1
    assert form.shared[0].participants.item(0).checkState() == Qt.CheckState.Checked
    button.click()
    assert not form.lines and form.shared[0].participants.count() == 0
    form.close()
    app.processEvents()


def test_missing_preprocessing_inputs_list_and_focus_then_save(window, cement_context):
    editor = window.evaluation_editor("gb-16780-2021")
    line = editor.form.lines[0]
    keys = ("cement.additives_preprocessing_kwh", "cement.gypsum_preprocessing_kwh")
    original = [line.fields[key].text() for key in keys]
    for key in keys:
        line.fields[key].clear()
    window.resize(1280, 800)
    window.show()
    window.navigate("evaluation")
    window.calculate_evaluation()
    QApplication.processEvents()
    assert editor.issue_list.topLevelItemCount() == 2
    assert all("水泥生产" in editor.issue_list.topLevelItem(i).text(0) for i in range(2))
    assert "不能作为正式评价结论" in editor.notice.text()
    assert state(cement_context) == (0, 0)
    for key in reversed(keys):
        field = line.fields[key]
        row = next(editor.issue_list.topLevelItem(i) for i in range(editor.issue_list.topLevelItemCount())
                   if field.accessibleName() in editor.issue_list.topLevelItem(i).text(1))
        editor.issue_list.itemWidget(row, 2).click()
        QApplication.processEvents()
        assert field.hasFocus()
        assert field.property("cementIssue")
        assert field.error_label.text()
        field.setText(original[keys.index(key)])
    assert editor.issue_list.isHidden()
    window.calculate_evaluation()
    assert state(cement_context) == (1, 1) and editor.view_record.isEnabled()


def test_empty_cement_page_then_complete_inventory(window, cement_context):
    editor = window.evaluation_editor("gb-16780-2021")
    editor.activate(window.current_standard)
    assert "数据已修改" not in editor.notice.text() and editor.results.isHidden()
    editor.form.organization.clear()
    line = editor.form.lines[0]
    for field in line.fields.values():
        if not field.isReadOnly():
            field.clear()
    line.fuels.table.setRowCount(0)
    window.calculate_evaluation()
    items = [editor.issue_list.topLevelItem(i).text(1) for i in range(editor.issue_list.topLevelItemCount())]
    assert any("企业名称" in item for item in items)
    assert any("原始燃料" in item for item in items)
    assert any("石膏" in item for item in items)
    assert not any("大气压" in item or "平均熟料配比" in item for item in items)
    line.fields["site.altitude_m"].setText("1501")
    assert any("大气压" in editor.issue_list.topLevelItem(i).text(1)
               for i in range(editor.issue_list.topLevelItemCount()))
    assert state(cement_context) == (0, 0)
