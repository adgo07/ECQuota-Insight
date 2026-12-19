"""只本地化本窗口的消息按钮，保留 Qt 标准返回值。"""
from PySide6.QtCore import QObject, QEvent
from PySide6.QtWidgets import QApplication, QMessageBox


class ChineseMessageButtons(QObject):
    @classmethod
    def shared(cls):
        """每个 QApplication 只装一次。监听器不持有任何业务窗口。"""
        application = QApplication.instance()
        if not hasattr(application, "_uebench_message_buttons"):
            listener = cls(application)
            application.installEventFilter(listener)
            application._uebench_message_buttons = listener
        return application._uebench_message_buttons

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show and isinstance(watched, QMessageBox):
            parent = watched.parentWidget()
            while parent is not None:
                if getattr(parent, "_message_buttons", None) is self:
                    localize_buttons(watched)
                    break
                parent = parent.parentWidget()
        return super().eventFilter(watched, event)


def localize_buttons(box):
    labels = [
        (QMessageBox.StandardButton.Ok, "确定"),
        (QMessageBox.StandardButton.No, "取消(&N)"),
        (QMessageBox.StandardButton.Cancel, "取消"),
    ]
    action = {
        "确认删除": "删除记录(&Y)",
        "确认恢复": "恢复并替换(&Y)",
        "移除生产线": "移除生产线(&Y)",
        "移除共用系统用量": "移除用量(&Y)",
    }.get(box.windowTitle())
    if action:
        labels.append((QMessageBox.StandardButton.Yes, action))
    # 未登记的 Yes 操作沿用应用译器，不能静默发明“继续”动作。
    for code, label in labels:
        button = box.button(code)
        if button:
            button.setText(label)


def friendly_error(exc: Exception, operation: str) -> str:
    """Keep error dialogs understandable and Chinese even for library errors."""
    detail = str(exc).strip()
    if detail and any("\u4e00" <= char <= "\u9fff" for char in detail):
        return f"{operation}：{detail}"
    return f"{operation}失败，请检查输入数据、单位和适用条件后重试。"
