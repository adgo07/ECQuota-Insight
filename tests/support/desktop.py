from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton


def _click(widget):
    assert widget.isVisible() and widget.isEnabled()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def _button(parent, text):
    return next(widget for widget in parent.findChildren(QPushButton) if widget.text() == text and widget.isVisible())


def _fill(editor, value):
    editor.setFocus()
    QTest.keyClicks(editor, value)
    assert editor.text() == value


def _fill_named(parent, name, value):
    editor = next(widget for widget in parent.findChildren(QLineEdit) if widget.accessibleName() == name)
    _fill(editor, value)


def _interact_with_modal(button, expected_type, interact):
    visited = []
    errors = []

    def visit():
        modal = QApplication.activeModalWidget()
        try:
            assert isinstance(modal, expected_type), f"预期对话框为 {expected_type.__name__}，实际为 {modal}"
            visited.append(modal)
            interact(modal)
        except BaseException as error:
            errors.append(error)
        finally:
            if modal is not None:
                modal.reject()

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(visit)
    timer.start(0)
    _click(button)
    timer.stop()
    if errors:
        raise errors[0]
    assert visited, "点击后未进入应有对话框"
