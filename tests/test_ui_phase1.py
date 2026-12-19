"""第一阶段共同样板行为；使用真实 Qt 控件和隔离数据库。"""
import os
from datetime import date
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QTabWidget
from tests.support.contexts import create_isolated_context
from uebench.domain.models import StandardDefinition, LifecycleStatus
from uebench.ui.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def installed_context(tmp_path):
    context = create_isolated_context(tmp_path / "app")
    for name in ("gb-29446-2019", "gb-16780-2021", "gb-21343-2023"):
        standard = StandardDefinition.model_validate_json((ROOT / "data/definitions" / (name+".json")).read_text(encoding="utf-8"))
        context.standards.install(standard)
    try:
        yield context
    finally:
        context.database.dispose()


@pytest.fixture
def window(installed_context, monkeypatch):
    app = QApplication.instance() or QApplication([])
    # 离屏平台默认只有 800×800；代表桌面宽度测试显式给定工作区，
    # 窗口约束本身另以大小屏、负坐标和掉屏用例验证。
    from PySide6.QtGui import QScreen
    from PySide6.QtCore import QRect
    monkeypatch.setattr(QScreen, "availableGeometry", lambda self: QRect(0, 0, 1920, 1080))
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.Ok)
    win = MainWindow(installed_context.desktop)
    win.evaluation_editor("gb-29446-2019").gb29446_organization.setText("合成选煤企业")
    win.show()
    app.processEvents()
    yield win
    win.close()

def test_help_and_discard_on_close(window):
    from PySide6.QtWidgets import QDialog, QTextEdit

    window.show_user_help()
    from PySide6.QtWidgets import QPushButton

    help_dialog = next(box for box in window.findChildren(QDialog) if box.windowTitle() == "使用帮助")
    next(button for button in help_dialog.findChildren(QPushButton) if button.text() == "打开用户手册").click()
    manual = next(box for box in window.findChildren(QDialog) if box.windowTitle() == "用户手册")
    assert "不判定准入值" in manual.findChild(QTextEdit).toPlainText()
    manual.close()
    window.start_formal_evaluation()
    window.evaluation_editor("gb-29446-2019").gb29446_electricity.setText("800")
    assert not window.close()
    window._discard_prompt.button(QMessageBox.StandardButton.Discard).click()
    assert not window.isVisible()
    assert window.context.application.count_evaluations() == 0


def test_ledger_back_keeps_filters_and_selection(window):
    from uebench.ui.management_records import ManagementRecordsDialog

    fill_and_calculate(window)
    window.navigate("records")
    ledger = ManagementRecordsDialog(window.context, window)
    ledger.open()
    ledger.search.setText("合成")
    ledger.kind.setCurrentIndex(1)
    ledger.year.setCurrentIndex(1)
    year = ledger.year.currentData()
    ledger.table.selectRow(0)
    ledger.open_selected()
    assert window.record_detail_page.back.text() == "返回企业汇总台账"
    window.record_detail_page.back.click()
    assert ledger.isVisible()
    assert ledger.search.text() == "合成" and ledger.kind.currentIndex() == 1
    assert ledger.year.currentData() == year and ledger.table.currentIndex().row() == 0
    ledger.close()


def row_for(window, sid):
    return next(r for r in range(window.standard_table.rowCount()) if window.standard_table.item(r, 0).data(Qt.UserRole) == sid)

def fill_and_calculate(window):
    window.start_formal_evaluation()
    coal_editor = window.evaluation_editor("gb-29446-2019")
    coal_editor.gb29446_coal_type.setCurrentIndex(coal_editor.gb29446_coal_type.findText("炼焦煤"))
    coal_editor.gb29446_process.setCurrentIndex(coal_editor.gb29446_process.findData("重介、浮选联合"))
    coal_editor.gb29446_electricity.setText("8000000")
    coal_editor.gb29446_raw_coal.setText("1000000")
    window.calculate_button.click()
    assert window.last_result_id

def test_shell_lists_working_entries_and_navigates_by_name(window):
    assert window.sidebar.isHidden()
    assert window.home_recent.isHidden()
    assert not window.home_empty_start.isHidden()
    assert list(window.home_task_buttons) == ["standards", "evaluation", "trials", "records"]
    keys = [window.navigation.item(row).data(Qt.UserRole) for row in range(window.navigation.count())]
    assert keys == ["home", "standards", "evaluation", "records"]
    for key in ("import", "factors"):
        window.navigate(key)
        assert window.pages.currentWidget() is window.page_widgets["home"]
    window.navigate("settings")
    assert window.sidebar.isHidden()
    assert not window.settings_page.home_button.isHidden()
    window.navigate("records")
    assert window.navigation.currentItem().data(Qt.UserRole) == "records"
    window.navigate("home")
    assert window.sidebar.isHidden()

@pytest.mark.parametrize("column", [0, 1])
def test_standard_number_and_title_open_same_detail_and_preserve_context(window, column):
    window.navigate("standards")
    window.standard_search.setText("29446")
    item = window.standard_table.item(0, column)
    rect = window.standard_table.visualItemRect(item)
    QTest.mouseClick(window.standard_table.viewport(), Qt.LeftButton, pos=rect.center())
    assert window.pages.currentWidget() is window.page_widgets["standard_detail"]
    assert not window.sidebar.isHidden()
    assert window.navigation.currentItem().data(Qt.UserRole) == "standards"
    assert not window.page_widgets["standard_detail"].findChildren(QTabWidget)
    window.navigate("standards")
    assert window.standard_search.text() == "29446"
    assert window.standard_table.currentRow() == 0

def test_three_standard_states_and_status_filter(window):
    assert window.standard_table.columnCount() == 5
    for sid, supported, phrase in (("gb-29446-2019", True, "映射已确认"), ("gb-16780-2021", True, "V1.2 已批准版"), ("gb-21343-2023", False, "不生成正式对标记录")):
        window.standard_table.selectRow(row_for(window, sid))
        window.show_standard_detail()
        assert phrase in window.standard_confirmation_label.text()
        assert (not window.industry_button.isHidden()) == (sid in {"gb-16780-2021", "gb-21343-2023"})
        assert window.standard_evaluate_button.isEnabled() == supported
        assert window.standard_indicator_table.rowCount() > 0
        if sid == "gb-29446-2019":
            assert "第3.1条" in window.standard_requirements_basis.text()
            assert "表1" in window.standard_requirements_basis.text()
            assert "第3.2条" in window.standard_requirements_basis.text()
        elif sid == "gb-16780-2021":
            assert "正式评价" in window.standard_confirmation_label.text()
            shown_metrics = {window.standard_indicator_table.item(index, 1).text()
                             for index in range(window.standard_indicator_table.rowCount())}
            assert "水泥单位产品综合能耗" in shown_metrics
            assert "水泥制备工段电耗" in shown_metrics
        else:
            assert window.standard_requirements_basis.text()
    window.standard_status_filter.setCurrentText("尚未实施")
    assert window.standard_table.rowCount() == 0
    window.standard_status_filter.setCurrentIndex(0)
    window.standard_search.setText("煤炭洗选")
    assert window.standard_table.rowCount() == 1

def test_result_saved_once_navigation_preserves_input_and_edits_invalidate(window):
    fill_and_calculate(window)
    rid = window.last_result_id
    assert window.context.application.count_evaluations() == 1
    coal_editor = window.evaluation_editor("gb-29446-2019")
    assert coal_editor.gb29446_result_grade.text() == "2级"
    assert coal_editor.gb29446_result_ed.text() == "6.64 kW·h/t"
    window.navigate("standards")
    window.start_formal_evaluation()
    assert coal_editor.gb29446_electricity.text() == "8000000"
    assert window.last_result_id == rid
    coal_editor.gb29446_electricity.setText("9000000")
    assert window.last_result_id is None
    assert "数据已修改" in coal_editor.gb29446_result_message.text()
    assert not coal_editor.export_word.isEnabled()
    assert not coal_editor.view_record.isEnabled()
    assert window.context.application.count_evaluations() == 1

def test_radio_linkage_and_responsive_fields(window):
    window.start_formal_evaluation()
    assert not window.eval_standard_choices.isHidden() and window.eval_standard.isHidden()
    assert "GB 29446-2019" in window.eval_standard.currentText()
    assert "选煤电力消耗限额" in window.eval_standard.currentText()
    coal_editor = window.evaluation_editor("gb-29446-2019")
    radio = next(b for b in coal_editor.coal_button_group.buttons() if b.text() == "动力煤")
    radio.click()
    assert coal_editor.gb29446_coal_type.currentText() == "动力煤"
    assert coal_editor.gb29446_process.currentData() is None
    assert coal_editor.gb29446_factor.text() == ""
    assert coal_editor.gb29446_factor.isReadOnly()
    window.resize(1180,760)
    QApplication.processEvents()
    assert coal_editor.gb29446_business_fields.columns == 1
    window.resize(1440,900)
    QApplication.processEvents()
    assert coal_editor.gb29446_business_fields.columns == 2

def test_home_failure_is_retryable_and_recent_values_are_saved(window, monkeypatch):
    fill_and_calculate(window)
    assert not window.home_recent.isHidden()
    assert window.home_empty_start.isHidden()
    assert window.home_recent.item(0, 0).text() == "合成选煤企业"
    year = window.evaluation_editor("gb-29446-2019").gb29446_year.text()
    assert window.home_recent.item(0, 1).text() == f"{year}年 全年"
    assert "6.64" in window.home_recent.item(0, 3).text()
    original = window.context.application.list_recent_evaluations
    monkeypatch.setattr(window.context.application, "list_recent_evaluations", lambda *a: (_ for _ in ()).throw(OSError("test")))
    window.refresh_home()
    assert "读取失败" in window.home_recent_notice.text()
    assert not window.home_retry.isHidden()
    assert window.home_recent.isHidden()
    assert window.home_empty_start.isHidden()
    monkeypatch.setattr(window.context.application, "list_recent_evaluations", original)
    window.home_retry.click()
    assert window.home_recent.rowCount() == 1
    assert window.home_retry.isHidden()

@pytest.mark.parametrize("render_failure", [False, True])
def test_saved_action_transition_never_recalculates_on_view(window, monkeypatch, render_failure):
    calls = []
    evaluate = window.context.application.evaluate
    def record_evaluation(request):
        calls.append(request)
        return evaluate(request)
    monkeypatch.setattr(window.context.application, "evaluate", record_evaluation)
    if render_failure:
        monkeypatch.setattr(window.evaluation_editor(), "show_result", lambda *a: (_ for _ in ()).throw(RuntimeError("render")))
    fill_and_calculate(window)
    saved = window.last_result_id
    assert len(calls) == 1
    assert window.calculate_button.text() == "更多操作"
    assert [a.text() for a in window.calculate_button.menu().actions()] == ["重新计算并生成新记录"]
    coal_editor = window.evaluation_editor("gb-29446-2019")
    assert coal_editor.view_record.isEnabled()
    if render_failure:
        assert "记录已保存" in coal_editor.gb29446_result_message.text()
        assert not coal_editor.export_word.isEnabled()
    coal_editor.view_record.click()
    assert window.record_detail_page.record_id == saved
    assert len(calls) == 1
    assert window.context.application.count_evaluations() == 1
    coal_editor.gb29446_electricity.setText("9000000")
    assert window.calculate_button.text() == "计算并判级"
    assert window.last_result_id is None
    assert not coal_editor.view_record.isEnabled()
    assert not coal_editor.export_word.isEnabled()
    window.navigate("evaluation")
    window.calculate_button.click()
    assert len(calls) == 2
    assert window.last_result_id != saved
    assert window.context.application.count_evaluations() == 2

def test_saved_record_remains_accessible_if_result_rendering_fails(window, monkeypatch):
    monkeypatch.setattr(window.evaluation_editor(), "show_result", lambda *a: (_ for _ in ()).throw(RuntimeError("render")))
    fill_and_calculate(window)
    assert window.context.application.count_evaluations() == 1
    coal_editor = window.evaluation_editor("gb-29446-2019")
    assert "记录已保存" in coal_editor.gb29446_result_message.text()
    assert coal_editor.view_record.isEnabled()
    assert not coal_editor.export_word.isEnabled()

def test_standard_read_failure_has_retry(window, monkeypatch):
    original = window.context.application.list_library_standards
    monkeypatch.setattr(window.context.application, "list_library_standards", lambda: (_ for _ in ()).throw(OSError("catalogue")))
    window.refresh_standards()
    assert "读取失败" in window.standard_count_label.text()
    assert not window.standard_retry.isHidden()
    window.standard_search.setText("29446")
    assert "读取失败" in window.standard_count_label.text()
    assert not window.standard_retry.isHidden()
    monkeypatch.setattr(window.context.application, "list_library_standards", original)
    window.standard_retry.click()
    assert window.standard_table.rowCount() == 1
    assert window.standard_library_detail_button.isEnabled()


def test_standard_filters_and_detail_reuse_one_catalogue_read(window, monkeypatch):
    application = window.context.application
    original = application.list_library_standards
    reads = []

    def load():
        reads.append("library")
        return original()

    monkeypatch.setattr(application, "list_library_standards", load)
    monkeypatch.setattr(
        application, "get_standard",
        lambda *_: pytest.fail("详情应使用与列表相同的目录数据"),
    )
    window.refresh_standards()
    window.navigate("standards")
    for text in ("2", "29", "294", "29446"):
        window.standard_search.setText(text)
    window.standard_status_filter.setCurrentText("当前有效")
    assert reads == ["library"]
    assert window.standard_table.rowCount() == 1
    assert "GB 29446" in window.standard_detail_title.text()
    window.show_standard_detail()
    assert window.pages.currentWidget() is window.page_widgets["standard_detail"]


@pytest.mark.parametrize(("standard_id", "platform"), [
    ("gb-29446-2019", "全国标准信息公共服务平台"),
    ("gb-16780-2021", "国家标准全文公开系统"),
])
def test_standard_detail_names_the_registered_source_platform(window, standard_id, platform):
    window.standard_table.selectRow(row_for(window, standard_id))
    assert window.standard_official_button.toolTip() == platform


def test_delete_unrelated_record_preserves_current_calculation(window, monkeypatch):
    fill_and_calculate(window)
    previous_id = window.last_result_id
    editor = window.evaluation_editor()
    editor.gb29446_electricity.setText("8000001")
    window.calculate_button.click()
    current_id = window.last_result_id
    assert current_id != previous_id
    window.navigate("records")
    row = next(
        row for row in range(window.record_table.rowCount())
        if window.record_table.item(row, 0).data(Qt.UserRole) == previous_id
    )
    window.record_table.selectRow(row)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    window.delete_selected_record()
    assert window.record_table.rowCount() == 1
    window.navigate("evaluation")
    assert window.last_result_id == editor.saved_id == current_id
    assert editor.view_record.isEnabled()


def test_history_render_failure_clears_actions_from_previous_record(window, monkeypatch):
    fill_and_calculate(window)
    previous_id = window.last_result_id
    window.view_record(previous_id)
    detail = window.record_detail_page
    assert detail.export_button.isEnabled()

    window.navigate("evaluation")
    window.evaluation_editor().gb29446_electricity.setText("8000001")
    window.calculate_button.click()
    current_id = window.last_result_id

    def fail_render(*_):
        raise RuntimeError("fixture rendering error")

    monkeypatch.setattr(detail, "show_record", fail_render)
    window.view_record(current_id)
    assert window.pages.currentWidget() is detail
    assert detail.record_id == current_id
    assert not detail.export_button.isEnabled()
    assert not detail.source_button.isEnabled()
    assert "记录展示失败" in detail.result_content.toPlainText()

def test_historical_catalogue_entry_is_reachable_by_status(window, installed_context, synthetic_catalogue):
    standard = window.context.application.get_standard("gb-21343-2023").model_copy(deep=True, update={
        "id": "gb-99999-2023", "number": "GB 99999-2023", "standard_family_id": "GB 99999",
        "lifecycle_status": LifecycleStatus.OBSOLETE, "obsolete_date": date(2026, 1, 1),
    })
    installed_context.standards.install(standard)
    window.refresh_standards()
    window.standard_status_filter.setCurrentText("历史/已替代")
    assert window.standard_table.rowCount() == 1
    assert window.standard_table.item(0, 0).data(Qt.UserRole) == "gb-99999-2023"


@pytest.mark.parametrize("size", [(1440, 900), (900, 600)])
def test_calculation_scrolls_to_heading_and_core_result_only_on_success(window, size):
    window.resize(*size)
    fill_and_calculate(window)
    for _ in range(4):
        QApplication.processEvents()
    viewport = window.evaluation_scroll.viewport()
    coal_editor = window.evaluation_editor("gb-29446-2019")
    for widget in (coal_editor.gb29446_result_heading, coal_editor.gb29446_result_ed, coal_editor.gb29446_result_grade):
        position = widget.mapTo(viewport, QPoint(0, 0))
        assert position.y() >= 0
        assert position.y() + widget.height() <= viewport.height()
    assert window.context.application.count_evaluations() == 1
    coal_editor.gb29446_electricity.setText("0")
    assert window.last_result_id is None
    assert not coal_editor.view_record.isEnabled()
    window.calculate_button.click()
    QApplication.processEvents()
    position = coal_editor.gb29446_electricity.mapTo(viewport, QPoint(0, 0))
    assert 0 <= position.y() < viewport.height()
    assert coal_editor.gb29446_electricity.hasFocus()
    assert window.context.application.count_evaluations() == 1
