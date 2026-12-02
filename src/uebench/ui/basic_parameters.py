"""可附着在现有数值录入项旁的基础量填写入口。"""

from copy import deepcopy
from decimal import Decimal

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from uebench.domain.basic_parameters import energy_units, equivalent_quantity_units, evaluate_basic_recipe, is_blank
from uebench.domain.models import parse_decimal

from .numeric_feedback import DecimalField
from .wheel_safe_combo import WheelSafeComboBox


def _text_label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _error_label():
    label = _text_label()
    label.setStyleSheet("color: #A6252C;")
    label.hide()
    return label


def _show_error(label, message):
    label.setText(message)
    label.setVisible(bool(message))


def _selector(label, placeholder="请选择"):
    editor = WheelSafeComboBox()
    editor.setAccessibleName(label)
    editor.setPlaceholderText(placeholder)
    return editor


def _set_options(editor, options, value):
    with QSignalBlocker(editor):
        editor.clear()
        editor.addItems(options)
        editor.setCurrentIndex(editor.findText(value))


def _value_text(value):
    return "" if value is None else str(value)


def _numeric_editor(label, parent, form, value=None, *, required=True, **rules):
    editor = DecimalField(label, required=required, **rules)
    editor.setText(_value_text(value))
    caption = QLabel(label, parent)
    caption.setBuddy(editor)
    form.addRow(caption, editor.feedback_widget)
    return editor


class _BasicRow(QGroupBox):
    changed = Signal()
    remove_requested = Signal(object)

    def __init__(self, repeatable):
        super().__init__()
        layout = QVBoxLayout(self)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(self.form)
        self.remove_button = QPushButton("删除本行")
        if not repeatable:
            self.remove_button.setParent(self)
            self.remove_button.hide()
        self.remove_button.clicked.connect(lambda: self.remove_requested.emit(self))


class _NumericRow(_BasicRow):
    def __init__(self, recipe, row, source_value):
        super().__init__(recipe.repeatable)
        self.editors = []
        values = row if row is not None else [None] * len(recipe.inputs)
        for column, text in zip(recipe.inputs, values, strict=True):
            value = source_value(column.reference) if column.reference is not None and source_value is not None else None
            linked = column.reference is not None and (
                not column.allow_manual_fallback or is_blank(text) and not is_blank(value)
            )
            if linked:
                current = _value_text(value).strip() or "待填写"
                self.form.addRow(column.caption, _text_label(f"引用：{current}"))
                self.editors.append(None)
            elif column.choices:
                editor = _selector(column.caption)
                for value, title in column.choices:
                    editor.addItem(title, value)
                editor.setCurrentIndex(editor.findData(text))
                self.form.addRow(column.caption, editor)
                editor.currentIndexChanged.connect(self.changed)
                self.editors.append(editor)
            else:
                minimum = Decimal(column.minimum) if column.minimum is not None else None
                maximum = Decimal(column.maximum) if column.maximum is not None else None
                domain = "positive" if minimum == 0 and not column.allow_zero else None
                editor = _numeric_editor(column.caption, self, self.form, text, minimum=minimum,
                                         maximum=maximum, domain=domain, required=column.default is None)
                editor.textChanged.connect(self.changed)
                self.editors.append(editor)
        if first_editor := next((editor for editor in self.editors if editor is not None), None):
            self.setFocusProxy(first_editor)

    def raw(self):
        return [editor.currentData() if isinstance(editor, WheelSafeComboBox) else
                editor.text().strip() if editor is not None else None for editor in self.editors]


_COMMON_ENERGY_QUANTITY_UNITS = (
    "kg", "t", "m³", "万m³", "Nm³", "万Nm³", "L", "kWh", "MWh", "kJ", "MJ", "GJ", "TJ",
)


class _EnergyRow(_BasicRow):
    def __init__(self, recipe, row):
        super().__init__(True)
        row = row or {}
        self.recipe = recipe
        heat = recipe.output_unit in {"kJ", "MJ", "GJ", "TJ"}
        self.name = QLineEdit(row.get("name", ""))
        self.name.setAccessibleName("能源名称")
        self.form.addRow("能源名称（选填）", self.name)
        self.setFocusProxy(self.name)
        self.mode = _selector("能源填报方式")
        self.mode.addItem("实物量 × 低位热值或热量系数" if heat else "实物量 × 折算系数", "custom")
        self.mode.addItem("已核定能源量", "converted")
        for factor in recipe.energy_factors:
            self.mode.addItem(factor.label, factor)
        mode_value = row.get("mode", "custom")
        if mode_value == "standard":
            self.mode.setCurrentIndex(self.mode.findText(row.get("factor", "")))
        else:
            self.mode.setCurrentIndex(self.mode.findData(mode_value))
        self.form.addRow("填报方式", self.mode)
        self.quantity = _numeric_editor("能源量", self, self.form, row.get("quantity"), domain="nonnegative")
        self.custom_unit = _selector("实物量单位", "选择或填写")
        self.custom_unit.setEditable(True)
        self.custom_unit.setInsertPolicy(self.custom_unit.InsertPolicy.NoInsert)
        self.custom_unit.addItems(_COMMON_ENERGY_QUANTITY_UNITS)
        self.custom_unit.setCurrentIndex(-1)
        self.custom_unit.lineEdit().setPlaceholderText("选择或填写")
        self.preset_unit = _selector("能源量单位")
        self.form.addRow("能源量单位", self.preset_unit)
        self.form.addRow("实物量单位", self.custom_unit)
        self.coefficient_label = "低位热值或热量系数" if heat else "折算系数"
        self.coefficient = _numeric_editor(self.coefficient_label, self, self.form, row.get("coefficient"), domain="positive")
        self.coefficient_caption = self.form.labelForField(self.coefficient.feedback_widget)
        self.basis = _selector("系数基准实物单位")
        self.form.addRow("系数基准实物单位", self.basis)
        self.numerator = _selector("系数折得单位")
        units = energy_units(recipe.output_unit)
        _set_options(self.numerator, units, row.get("coefficient_output_unit") or recipe.output_unit)
        self.form.addRow("系数折得单位", self.numerator)
        self.source = QLineEdit(row.get("source", "") if mode_value == "custom" else "")
        self.source.setAccessibleName("系数来源")
        self.form.addRow("系数来源（选填）", self.source)
        self.standard_basis = _text_label()
        self.form.addRow("标准系数", self.standard_basis)
        self.deduct = QCheckBox("本行从合计扣减")
        if recipe.allow_deductions:
            self.deduct.setChecked(row.get("deduct", False))
            self.form.addRow(self.deduct)
        if mode_value == "custom":
            self.custom_unit.setEditText(row.get("unit", ""))
        self._refresh_mode(row.get("unit", ""))
        self._refresh_basis(row.get("basis_unit", ""))
        self.mode.currentIndexChanged.connect(lambda: self._refresh_mode())
        self.custom_unit.currentTextChanged.connect(lambda: self._refresh_basis())
        for editor in (self.name, self.quantity, self.coefficient, self.source):
            editor.textChanged.connect(self.changed)
        for editor in (self.preset_unit, self.basis, self.numerator):
            editor.currentIndexChanged.connect(self._refresh_coefficient_unit)
        self.deduct.toggled.connect(self.changed)

    def _refresh_mode(self, unit=""):
        mode = self.mode.currentData()
        custom = mode == "custom"
        standard = mode is not None and mode not in ("custom", "converted")
        self.form.setRowVisible(self.custom_unit, custom)
        self.form.setRowVisible(self.preset_unit, not custom)
        self.form.setRowVisible(self.coefficient.feedback_widget, custom)
        self.form.setRowVisible(self.basis, custom)
        self.form.setRowVisible(self.numerator, custom and self.numerator.count() > 1)
        self.form.setRowVisible(self.source, custom)
        self.form.setRowVisible(self.standard_basis, standard)
        if standard:
            _set_options(self.preset_unit, equivalent_quantity_units(mode.input_unit), unit or mode.input_unit)
            self.standard_basis.setText(f"{mode.coefficient} {mode.output_unit}/{mode.input_unit} · {mode.source}")
        elif mode == "converted":
            _set_options(self.preset_unit, energy_units(self.recipe.output_unit), unit)
        self.changed.emit()

    def _refresh_basis(self, value=""):
        unit = self.custom_unit.currentText().strip()
        units = equivalent_quantity_units(unit) if unit else ()
        previous = value or self.basis.currentText()
        _set_options(self.basis, units, previous if previous in units else unit)
        self._refresh_coefficient_unit()

    def _refresh_coefficient_unit(self):
        basis = self.basis.currentText()
        title = self.coefficient_label
        if basis:
            title = f"{title}（{self.numerator.currentText()}/{basis}）"
        self.coefficient_caption.setText(title)
        self.coefficient.setAccessibleName(title)
        self.changed.emit()

    def raw(self):
        mode = self.mode.currentData()
        result = {"name": self.name.text().strip(), "quantity": self.quantity.text().strip(),
                  "deduct": self.recipe.allow_deductions and self.deduct.isChecked()}
        if mode == "custom":
            result.update(mode=mode, unit=self.custom_unit.currentText().strip(),
                          coefficient=self.coefficient.text().strip(), source=self.source.text().strip(),
                          basis_unit=self.basis.currentText(), coefficient_output_unit=self.numerator.currentText())
        elif mode == "converted" or mode is None:
            result.update(mode=mode, unit=self.preset_unit.currentText())
        else:
            result.update(mode="standard", unit=self.preset_unit.currentText(), factor=mode.label,
                          coefficient=str(mode.coefficient), source=mode.source,
                          basis_unit=mode.input_unit, coefficient_output_unit=mode.output_unit)
        return result


class _BasicParameterDialog(QDialog):
    def __init__(self, label, recipe, rows, source_value, validate, parent):
        super().__init__(parent)
        self.recipe = recipe
        self.source_value = source_value
        self.validate = validate
        self.row_editors = []
        self.chosen_rows = None
        self.checked = False
        self.setWindowTitle(f"基础量 · {label}")
        self.resize(560, 510)
        layout = QVBoxLayout(self)
        if recipe.instructions:
            layout.addWidget(_text_label(recipe.instructions))
        self.scroll = QScrollArea()
        self.scroll.setAccessibleName("基础量明细")
        self.scroll.setWidgetResizable(True)
        content = QWidget()
        self.row_layout = QVBoxLayout(content)
        self.row_layout.addStretch()
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll, 1)
        if recipe.repeatable:
            add = QPushButton("添加一行")
            add.clicked.connect(lambda: self.add_row(scroll=True))
            layout.addWidget(add, alignment=Qt.AlignmentFlag.AlignLeft)
        self.preview = _text_label()
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.preview)
        self.error = _error_label()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox()
        if rows is not None:
            manual = buttons.addButton("改填核定值", QDialogButtonBox.ButtonRole.ActionRole)
            manual.clicked.connect(self.accept)
        cancel = buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        cancel.clicked.connect(self.reject)
        apply = buttons.addButton("采用计算值", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setProperty("role", "primary")
        apply.setDefault(True)
        apply.clicked.connect(self.apply)
        layout.addWidget(buttons)
        for row in rows or [None]:
            self.add_row(row)

    def add_row(self, raw=None, *, scroll=False):
        if self.recipe.operation == "energy":
            row = _EnergyRow(self.recipe, raw)
        else:
            row = _NumericRow(self.recipe, raw, self.source_value)
        if self.recipe.repeatable:
            row.layout().addWidget(row.remove_button, alignment=Qt.AlignmentFlag.AlignRight)
        row.changed.connect(self.refresh)
        row.remove_requested.connect(self.remove_row)
        self.row_editors.append(row)
        self.row_layout.insertWidget(self.row_layout.count() - 1, row)
        self.refresh_rows()
        if scroll:
            row.setFocus()
            self.scroll.ensureWidgetVisible(row)

    def remove_row(self, row):
        index = self.row_editors.index(row)
        self.row_editors.remove(row)
        self.row_layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self.refresh_rows()
        if self.row_editors:
            next_row = self.row_editors[min(index, len(self.row_editors) - 1)]
            next_row.setFocus()
            self.scroll.ensureWidgetVisible(next_row)

    def refresh_rows(self):
        for index, row in enumerate(self.row_editors, 1):
            if self.recipe.repeatable:
                row.setTitle(f"第 {index} 行")
                row.remove_button.setAccessibleName(f"删除第 {index} 行")
            row.remove_button.setEnabled(len(self.row_editors) > 1)
        self.refresh()

    def refresh(self):
        self.preview.clear()
        rows = [row.raw() for row in self.row_editors]
        try:
            value = str(evaluate_basic_recipe(self.recipe, rows, source_value=self.source_value))
            if error := self.validate(value):
                raise ValueError(error)
        except (ValueError, TypeError) as exc:
            _show_error(self.error, str(exc) if self.checked else "")
            return None
        self.preview.setText(f"计算值：{value} {self.recipe.output_unit}".rstrip())
        _show_error(self.error, "")
        return rows

    def apply(self):
        self.checked = True
        self.chosen_rows = self.refresh()
        if self.chosen_rows is not None:
            self.accept()


class BasicParameterControl(QWidget):
    """对话框提交明细后沿用原数值入口，并保留可重放的原始明细。"""

    rowsChanged = Signal()

    def __init__(self, editor, label, recipe, parent=None, *, source_value=None):
        super().__init__(parent)
        self.editor = editor
        self.label = label
        self.recipe = recipe
        self.source_value = source_value
        self._rows = None
        self._manual = None
        self._was_locked = False
        self._refreshing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.button = QPushButton("按基础量计算")
        self.button.setAccessibleName(f"按基础量计算{label}")
        self.button.clicked.connect(self.open)
        layout.addWidget(self.button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.error = _error_label()
        layout.addWidget(self.error)

    def rows(self):
        return deepcopy(self._rows)

    def open(self):
        dialog = _BasicParameterDialog(self.label, self.recipe, self._rows, self.source_value,
                                       self.validate_value, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_rows(dialog.chosen_rows)
        dialog.deleteLater()

    def apply_rows(self, rows):
        if rows is None:
            if self._rows is not None:
                self._rows = None
                self._lock_editor(self._was_locked)
                if isinstance(self.editor, QComboBox):
                    self.editor.setCurrentIndex(self._manual)
                else:
                    self.editor.setText(self._manual)
                self.button.setText("按基础量计算")
                self.button.setAccessibleName(f"按基础量计算{self.label}")
                _show_error(self.error, "")
                self.editor.setFocus()
                self.rowsChanged.emit()
            return
        if self._rows is None:
            if isinstance(self.editor, QComboBox):
                self._manual = self.editor.currentIndex()
                self._was_locked = self.editor.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled)
            else:
                self._manual = self.editor.text()
                self._was_locked = self.editor.isReadOnly()
        self._rows = deepcopy(rows)
        self._lock_editor(True)
        self.button.setText("查看或编辑基础量")
        self.button.setAccessibleName(f"查看或编辑{self.label}的基础量")
        self.refresh()
        self.rowsChanged.emit()

    def refresh(self, *_):
        if self._rows is None or self._refreshing:
            return
        self._refreshing = True
        try:
            try:
                value = str(evaluate_basic_recipe(self.recipe, self._rows, source_value=self.source_value))
                error = self.validate_value(value)
            except (ValueError, TypeError) as exc:
                value, error = "", str(exc)
            _show_error(self.error, error)
            if isinstance(self.editor, QComboBox):
                self.editor.setCurrentIndex(self._choice_index(value) if not error else -1)
            else:
                self.editor.setText("" if error else value)
        finally:
            self._refreshing = False

    def check_on_submit(self):
        self.refresh()
        return self.error.text()

    def _lock_editor(self, locked):
        if isinstance(self.editor, QComboBox):
            self.editor.setEnabled(not locked)
        else:
            self.editor.setReadOnly(locked)

    def _choice_index(self, value):
        number = parse_decimal(value, field_name=self.label)
        for index in range(self.editor.count()):
            try:
                choice = parse_decimal(self.editor.itemData(index), field_name=self.label)
            except (TypeError, ValueError):
                continue
            if number == choice:
                return index
        return -1

    def validate_value(self, value):
        if isinstance(self.editor, QComboBox):
            if self._choice_index(value) == -1:
                return f"计算值 {value} 不对应{self.label}的适用表值。"
            return ""
        return self.editor.validate_value(value)
