"""管理人员从企业资料检索标准、筛选工艺并继续试算。"""

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from uebench.ui.cement_trial import CementTrialDialog
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from .test_industry_benchmark import standard_for
from .test_ui_phase1 import installed_context, window


def test_standard_number_from_enterprise_documents(window):
    window.navigate("standards")
    for query in ("ＧＢ　２９４４６－２０１９", "gb29446 – 2019", "选煤 29446"):
        window.standard_search.setText(query)
        assert window.standard_table.rowCount() == 1
        assert window._selected_library_standard_id() == "gb-29446-2019"
    window.standard_search.setText("GB29446-2021")
    assert window.standard_table.rowCount() == 0
    assert not window.standard_library_evaluate_button.isEnabled()


def test_scroll_keeps_filter_but_keyboard_can_change_it(window):
    for page, selector in (("standards", window.standard_status_filter),
                           ("records", window.record_status_filter)):
        window.navigate(page)
        selector.setFocus()
        event = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, -120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(selector, event)
        assert selector.currentIndex() == 0
        QTest.keyClick(selector, Qt.Key_Down)
        assert selector.currentIndex() == 1


def test_filtered_out_process_cannot_be_edited_or_accidentally_submitted(monkeypatch):
    app = QApplication.instance() or QApplication([])
    dialog = IndustryDialog(standard_for("gb-21351-2023"), None)
    dialog.show()
    app.processEvents()
    try:
        old_index = next(i for i in range(dialog.product.count()) if "热轧" not in dialog.product.itemText(i))
        dialog.product.setCurrentIndex(old_index)
        original = dialog.product.currentData()
        editor = next(iter(dialog.editors.values()))[0]
        editor.setText("96")
        dialog.search.setFocus()
        dialog.search.setText("无此产品")
        assert not editor.isEnabled()
        QTest.keyClick(dialog.search, Qt.Key_Return)
        assert "清空筛选" in dialog.error.text()
        dialog.search.setText("热轧")
        QTest.keyClick(dialog.search, Qt.Key_Enter)
        assert dialog.product.view().isVisible()
        dialog.product.hidePopup()
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: False)
        dialog.product.setCurrentIndex(0)
        assert dialog.product.currentData() == original
        assert editor.isEnabled() and editor.text() == "96"
        assert not dialog.error.text()
        dialog.search.setText("热轧")
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
        dialog.product.setCurrentIndex(0)
        assert dialog.product.currentData() != original
        assert dialog.scroll.isEnabled()
    finally:
        dialog.hide()
        dialog.close()


def test_invalid_enterprise_file_does_not_echo_contents(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    dialog = IndustryDialog(standard_for("gb-36888-2018"), None)
    path = tmp_path / "试算.json"
    path.write_text('{"organization":"内部企业资料"}', encoding="utf-8")
    warnings = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, message: warnings.append(message))
    dialog.open_saved()
    assert len(warnings) == 1 and "试算文件" in warnings[0]
    assert "内部企业资料" not in warnings[0] and "format_version" not in warnings[0]
    dialog.close()


def test_cement_trial_protects_unsaved_form_and_resets_after_save(monkeypatch):
    app = QApplication.instance() or QApplication([])
    dialog = CementTrialDialog(standard_for("gb-16780-2021"), None)
    dialog.show()
    app.processEvents()
    try:
        assert not dialog.has_unsaved_inputs()
        dialog.form.organization.setText("水泥粉磨站")
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: False)
        dialog.close()
        assert dialog.isVisible() and dialog.form.organization.text() == "水泥粉磨站"
        line = dialog.form.lines[0]
        line.mode.setCurrentIndex(line.mode.findData("purchased_clinker_grinding"))
        line.fields["cement.production_t"].setText("1000")
        line.fields["cement.preparation_electricity_kwh"].setText("29000")
        monkeypatch.setattr(ResultDialog, "exec", lambda result: setattr(result, "saved", True))
        dialog.run()
        assert not dialog.has_unsaved_inputs(), dialog.error.text()
        line.fields["cement.production_t"].setText("1200")
        assert dialog.has_unsaved_inputs()
        monkeypatch.setattr(dialog, "confirm_discard", lambda *_: True)
        dialog.close()
        assert not dialog.isVisible()
    finally:
        dialog.hide()
        dialog.close()


def test_windows_share_one_listener_without_changing_unrelated_dialogs(window):
    from PySide6.QtWidgets import QMessageBox, QWidget
    from uebench.ui.message_box import ChineseMessageButtons

    assert window._message_buttons.parent() is QApplication.instance()
    for _ in range(2):
        window.close()
        assert ChineseMessageButtons.shared() is window._message_buttons
        window.show()
        for parent, expected in ((QWidget(window), "删除记录(&Y)"), (QWidget(), "原文")):
            box = QMessageBox(parent)
            box.setWindowTitle("确认删除")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            button = box.button(QMessageBox.StandardButton.Yes)
            button.setText("原文")
            box.show()
            assert button.text() == expected
            box.close()
            parent.close()
