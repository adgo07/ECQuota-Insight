"""录入中的十进制错误可定位，按键、粘贴、失焦和更正保留原文。"""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from uebench.ui.numeric_feedback import DecimalField, bind_decimal_columns


def test_decimal_field_preserves_incomplete_and_signed_input():
    app = QApplication.instance() or QApplication(["input-feedback", "-platform", "offscreen"])
    page = QWidget()
    body = QVBoxLayout(page)
    edit = DecimalField("厂区海拔")
    body.addWidget(edit.feedback_widget)
    next_button = QPushButton("下一项")
    body.addWidget(next_button)
    page.show()
    page.activateWindow()
    edit.setFocus()
    app.processEvents()
    try:
        QTest.keyClicks(edit, "-")
        assert edit.text() == "-"
        assert not edit.error_label.isVisible()
        QTest.keyClick(edit, Qt.Key.Key_Tab)
        assert "厂区海拔" in edit.error_label.text()
        assert edit.error_label.isVisible()
        assert next_button.hasFocus()

        edit.setFocus()
        edit.selectAll()
        app.clipboard().setText("NaN")
        edit.paste()
        assert "有限十进制" in edit.error_label.text()
        assert edit.text() == "NaN"
        edit.selectAll()
        QTest.keyClicks(edit, "-001.000e+2")
        QTest.keyClick(edit, Qt.Key.Key_Tab)
        assert edit.text() == "-001.000e+2"
        assert not edit.error_label.isVisible()
        edit.clear()
        assert not edit.error_label.isVisible()
    finally:
        page.close()


def test_decimal_table_names_invalid_row_and_clears_after_edit(capsys):
    app = QApplication.instance() or QApplication(["input-feedback", "-platform", "offscreen"])
    page = QWidget()
    body = QVBoxLayout(page)
    table = QTableWidget(2, 2)
    table.setHorizontalHeaderLabels(["燃料名称", "低位发热量"])
    body.addWidget(table)
    feedback = bind_decimal_columns(table, {1: "positive"}, context="燃料")
    body.addWidget(feedback)
    next_button = QPushButton("下一项")
    body.addWidget(next_button)
    table.setItem(0, 1, QTableWidgetItem(""))
    item = QTableWidgetItem("0.00")
    table.setItem(1, 1, item)
    page.show()
    page.activateWindow()
    app.processEvents()
    try:
        assert "燃料第 2 行 · 低位发热量" in feedback.text()
        assert "大于 0" in item.toolTip()
        table.setCurrentItem(item)
        table.editItem(item)
        app.processEvents()
        editor = app.focusWidget()
        editor.selectAll()
        QTest.keyClicks(editor, ".")
        assert not feedback.isVisible()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        app.processEvents()
        assert item.text() == "."
        assert "燃料第 2 行 · 低位发热量" in feedback.text()
        assert "填写数字，例如 8500" in feedback.text()
        table.editItem(item)
        app.processEvents()
        editor = app.focusWidget()
        editor.selectAll()
        app.clipboard().setText("0001.2500")
        editor.paste()
        next_button.setFocus()
        app.processEvents()
        assert item.text() == "0001.2500"
        assert not item.toolTip()
        assert not feedback.isVisible()
    finally:
        page.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert "Traceback" not in capsys.readouterr().err


def test_grouped_display_preserves_decimal_lexeme_on_blur_and_copy():
    from uebench.ui.numeric_feedback import grouped_decimal_text
    app = QApplication.instance() or QApplication(["input-feedback", "-platform", "offscreen"])
    edit = DecimalField("电耗")
    for raw, shown in (("6720000", "6,720,000"), ("-1200.050", "-1,200.050"), ("+0012.", "+0,012."),
                       ("1e+5", "1e+5"), ("12.3", "12.3"), ("1E-", "1E-")):
        assert grouped_decimal_text(raw) == shown
        edit.setText(raw)
        edit.grab()
        assert edit.text() == raw
    edit.setText("1200000")
    edit.selectAll()
    edit.copy()
    assert app.clipboard().text() == "1200000"
