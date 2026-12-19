"""在录入位置提示十进制格式和已知值域，提交仍由原有业务入口校验。"""
import re
from decimal import localcontext

from PySide6.QtCore import QPersistentModelIndex, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import QLabel, QLineEdit, QStyle, QStyleOptionFrame, QStyledItemDelegate, QVBoxLayout, QWidget
from shiboken6 import isValid

from uebench.domain.models import parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE


_PARTIAL_DECIMAL = re.compile(r"[+-]?\.?|[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?")
_ERROR_COLOR = "#A6252C"
_EDITOR_ERROR_STYLE = f"QLineEdit {{ border-color: {_ERROR_COLOR}; }}"


def grouped_decimal_text(text):
    """为普通十进制的整数部分分组；保留符号、小数尾零和用户的实际输入。"""
    match = re.fullmatch(r"([+-]?)([0-9]{4,})(\.[0-9]*)?", text)
    if not match:
        return text
    sign, integer, fraction = match.groups()
    first = len(integer) % 3 or 3
    groups = [integer[:first], *(integer[i:i+3] for i in range(first, len(integer), 3))]
    return sign + ",".join(groups) + (fraction or "")


def decimal_error(text, label, *, domain=None, minimum=None, maximum=None, integral=False, decimal_places=None, editing=False):
    raw = text.strip()
    if not raw or (editing and _PARTIAL_DECIMAL.fullmatch(raw)):
        return ""
    with localcontext(PROFILE.decimal_context()):
        try:
            number = parse_decimal(raw, field_name=label)
        except ValueError as exc:
            if exc.__cause__ is not None:
                return f"请为{label}填写数字，例如 8500。"
            return f"{exc}。"
        if domain == "positive" and number <= 0:
            return f"{label}必须大于 0。"
        if domain == "nonnegative" and number < 0:
            return f"{label}不能为负数。"
        if minimum is not None and number < minimum:
            return f"{label}不能小于 {minimum}。"
        if maximum is not None and number > maximum:
            return f"{label}不能大于 {maximum}。"
        if decimal_places is not None and not number.is_zero():
            _, digits, exponent = number.as_tuple()
            excess = -exponent - decimal_places
            if excess > 0 and any(digits[-excess:]):
                return f"{label}最多允许 {decimal_places} 位小数。"
        if integral and number != number.to_integral_value():
            return f"{label}必须填写整数。"
    return ""


def _error_label():
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {_ERROR_COLOR};")
    label.hide()
    return label


def _display_error(label, message):
    label.setText(message)
    label.setVisible(bool(message))


def _mark_editor(editor, message):
    if editor.accessibleDescription() != message:
        editor.setStyleSheet(_EDITOR_ERROR_STYLE if message else "")
        editor.setAccessibleDescription(message)


class DecimalField(QLineEdit):
    def __init__(self, label, *, domain=None, minimum=None, maximum=None, integral=False, required=False,
                 decimal_places=None, series=False, validate_text=None):
        super().__init__()
        self.setAccessibleName(label)
        self.required = required
        self._touched = False
        self._series = series
        self._validate_text = validate_text
        self._rules = {"domain": domain, "minimum": minimum, "maximum": maximum, "integral": integral,
                       "decimal_places": decimal_places}
        self.feedback_widget = QWidget()
        body = QVBoxLayout(self.feedback_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(3)
        body.addWidget(self)
        self.error_label = _error_label()
        body.addWidget(self.error_label)
        self.textChanged.connect(self.refresh_feedback)
        self.textEdited.connect(self._observe_edit)

    def _observe_edit(self, _text):
        self._touched = True

    def _input_error(self, editing, raw=None):
        raw = (self.text() if raw is None else raw).strip()
        if not raw:
            return ""
        label = self.accessibleName()
        if self._validate_text:
            try:
                with localcontext(PROFILE.decimal_context()):
                    self._validate_text(raw)
            except ValueError as exc:
                return f"{label}：{exc}"
            return ""
        if self._series:
            parts = raw.replace("；", ";").split(";")
            for i, part in enumerate(parts, 1):
                name = f"{label} · 第 {i} 项"
                if not part.strip() and not (editing and i == len(parts)):
                    return f"{name}缺少数值。"
                error = decimal_error(part, name, editing=editing and i == len(parts), **self._rules)
                if error:
                    return error
            return ""
        return decimal_error(raw, label, editing=editing, **self._rules)

    def validate_value(self, raw):
        """按本字段规则检查派生值，保留现有编辑和提示状态。"""
        return self._input_error(False, raw)

    def refresh_feedback(self, _text=None, *, complete=False):
        editing = self.hasFocus() and not complete
        message = ""
        if not self.isReadOnly():
            message = self._input_error(editing)
            if self.required and self._touched and not editing and not self.text().strip():
                message = f"请填写{self.accessibleName()}。"
        if self.error_label.text() != message:
            _mark_editor(self, message)
            _display_error(self.error_label, message)

    def check_on_submit(self):
        self._touched = True
        self.refresh_feedback(complete=True)
        return self.error_label.text()

    def paintEvent(self, event):
        raw = self.text()
        shown = grouped_decimal_text(raw) if not self.hasFocus() and not self._series else raw
        if shown == raw or self.echoMode() != QLineEdit.EchoMode.Normal:
            return super().paintEvent(event)
        # 绘制只读外观；QLineEdit.text()、信号、剪贴板与提交过程仍使用原文。
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option, painter, self)
        rect = self.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, self)
        rect = rect.marginsRemoved(self.textMargins()).adjusted(2, 0, -2, 0)
        painter.setPen(option.palette.color(QPalette.ColorRole.Text))
        shown = option.fontMetrics.elidedText(shown, Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, self.alignment() | Qt.AlignmentFlag.AlignVCenter, shown)
        painter.end()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.refresh_feedback(complete=True)


class _DecimalTableFeedback(QStyledItemDelegate):
    def __init__(self, table, columns, context):
        super().__init__(table)
        self.table = table
        self.columns = columns
        self.context = context
        self.label = _error_label()
        self._active = None
        table.itemChanged.connect(self.refresh)
        table.model().rowsRemoved.connect(self.refresh)
        table.model().modelReset.connect(self.refresh)

    def displayText(self, value, locale):
        return grouped_decimal_text(super().displayText(value, locale))

    def _label(self, row, column):
        return f"{self.context}第 {row + 1} 行 · {self.table.horizontalHeaderItem(column).text()}"

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        editor.setAccessibleName(self._label(index.row(), index.column()))
        persistent = QPersistentModelIndex(index)

        def update(raw):
            if persistent.isValid():
                self._active = (persistent, raw)
                message = decimal_error(raw, self._label(persistent.row(), persistent.column()),
                                        domain=self.columns[persistent.column()], editing=True)
                _mark_editor(editor, message)
                self.refresh()

        editor.textChanged.connect(update)
        return editor

    def destroyEditor(self, editor, index):
        self._active = None
        super().destroyEditor(editor, index)
        self.refresh()

    def refresh(self, *_):
        # QTableWidget 的内部模型在表格销毁时仍可能发出 modelReset。
        if not isValid(self.table) or not isValid(self.label):
            return
        messages = []
        with QSignalBlocker(self.table):
            for row in range(self.table.rowCount()):
                for column, domain in self.columns.items():
                    item = self.table.item(row, column)
                    if item is None:
                        continue
                    label = self._label(row, column)
                    message = (decimal_error(item.text(), label, domain=domain)
                               if item.flags() & Qt.ItemFlag.ItemIsEnabled else "")
                    if item.toolTip() != message:
                        item.setToolTip(message)
                        item.setData(Qt.ItemDataRole.BackgroundRole, QColor("#FCEBEC") if message else None)
                        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, message or None)
                    if self._active is not None:
                        index, raw = self._active
                        if index.isValid() and (index.row(), index.column()) == (row, column):
                            message = decimal_error(raw, label, domain=domain, editing=True)
                    if message:
                        messages.append(message)
        _display_error(self.label, "\n".join(messages))


def bind_decimal_columns(table, columns, *, context):
    """给指定列提供可撤销的文本编辑，返回应放在表格下方的提示标签。"""
    feedback = _DecimalTableFeedback(table, columns, context)
    for column in columns:
        table.setItemDelegateForColumn(column, feedback)
    feedback.refresh()
    return feedback.label
