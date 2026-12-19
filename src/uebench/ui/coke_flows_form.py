"""焦炭原始能流录入。折标计算统一由领域层完成。"""
from uuid import uuid4

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from uebench.application.scientific_symbols import display_unit
from uebench.domain.coke_flows import (
    COMPONENTS, FUEL_IDS, REFERENCES, STEAM_IDS, CokeFlow, find_steam_node, verified_flow_reference_payload,
)
from uebench.domain.coke_reference import SATURATED_STEAM, SUPERHEATED_STEAM
from uebench.domain.gb21342 import LABELS, CokeCalculationError, _optional_number
from .numeric_feedback import bind_decimal_columns
from .wheel_safe_combo import WheelSafeComboBox


(COMPONENT, ENERGY, QUANTITY, UNIT, COEFFICIENT, COEFFICIENT_UNIT, SOURCE, PRESSURE,
 TEMPERATURE, METHOD, NODE, HEAT, HEAT_UNIT, ENTHALPY) = range(14)
_EDITABLE = Qt.ItemIsSelectable | Qt.ItemIsEditable | Qt.ItemIsEnabled
_ENERGY_OPTIONS = [(v[0], k) for k, v in REFERENCES.items()] + [
    ("饱和蒸汽", "saturated_steam"), ("过热蒸汽", "superheated_steam"),
    ("其他燃料", "other_fuel"), ("其他能源或工质", "other"), ("已折标能流", "standard_coal"),
]
_METHOD_NAMES = {
    "reference": "标准表列系数", "steam_table": "蒸汽查表", "coefficient": "实测有效系数",
    "heat": "实测低位热值", "enthalpy": "实测蒸汽热焓",
}
_METHOD_FIELDS = {
    "coefficient": (COEFFICIENT, COEFFICIENT_UNIT, SOURCE),
    "steam_table": (NODE, PRESSURE, TEMPERATURE),
    "heat": (HEAT, HEAT_UNIT, SOURCE),
    "enthalpy": (ENTHALPY, SOURCE),
}
_TEXT_FIELDS = (QUANTITY, COEFFICIENT, SOURCE, PRESSURE, TEMPERATURE, HEAT, ENTHALPY)
_STEAM_TABLES = {"saturated_steam": SATURATED_STEAM, "superheated_steam": SUPERHEATED_STEAM}
_UNITS = ("kg", "t", "m³", "kWh", "MWh", "MJ", "GJ", "kgce", "tce")
_CONVERSIONS = verified_flow_reference_payload()["unit_conversions"]
_COLUMN_WIDTHS = (170, 170, 88, 76, 92, 108, 144, 126, 90, 138, 160, 122, 112, 138)
_COMBO_COLUMNS = (COMPONENT, ENERGY, UNIT, COEFFICIENT_UNIT, METHOD, NODE, HEAT_UNIT)
_CELL_INSETS = 5  # 两侧各 2 DIP，加一条网格线


def _methods(energy):
    if energy in ("dry_clean_coal", "dry_coke", "standard_coal"):
        return ("reference",)
    if energy == "other":
        return ("coefficient",)
    if energy == "other_fuel":
        return ("heat", "coefficient")
    if energy in STEAM_IDS:
        return ("steam_table", "enthalpy", "coefficient")
    if energy in FUEL_IDS:
        return ("reference", "heat", "coefficient")
    return ("reference", "coefficient")


def _units_for_base(base):
    return [base, *(source for source, target, _ in _CONVERSIONS if target == base)]


def _quantity_units(energy):
    if energy == "other_fuel":
        return ("kg", "t", "m³")
    if energy == "other":
        return _UNITS
    if energy == "standard_coal":
        return _units_for_base("kgce")
    if energy in STEAM_IDS:
        return _units_for_base("kg")
    return _units_for_base(REFERENCES[energy][1])


class CokeFlowsForm(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        body = QVBoxLayout(self)
        hint = QLabel("每股能流只填一行。驰/弛放气请选择“其他能源或工质”，填写有效系数。")
        hint.setWordWrap(True)
        body.addWidget(hint)
        labels = (
            "分量", "能源/工质", "数量", "单位", "实测系数", "系数单位", "实测来源（选填）",
            "绝对压力（MPa）", "温度（℃）", "折标方式", "蒸汽表列节点", "收到基低位热值", "热值单位", "实测热焓（kJ/kg）",
        )
        self.table = QTableWidget(0, len(labels))
        self.table.setAccessibleName("焦炭原始能流明细")
        self.table.setStyleSheet("""
            QTableWidget::item { padding: 2px; }
            QComboBox { padding: 5px 4px; padding-right: 22px; }
            QComboBox::drop-down { width: 18px; }
        """)
        self.table.setHorizontalHeaderLabels(labels)
        header = self.table.horizontalHeader()
        header.moveSection(header.visualIndex(METHOD), 2)
        header.moveSection(header.visualIndex(NODE), 5)
        header.moveSection(header.visualIndex(SOURCE), len(labels) - 1)
        self.table.setMinimumHeight(240)
        self.table.setMaximumHeight(360)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.itemChanged.connect(self._changed)
        body.addWidget(self.table)
        changes = QLabel("更改能源会清空该行数量和折标数据。更改折标方式会清空该行折标数据。")
        changes.setWordWrap(True)
        body.addWidget(changes)
        body.addWidget(bind_decimal_columns(
            self.table, {QUANTITY: "nonnegative", COEFFICIENT: "nonnegative", PRESSURE: None,
                         TEMPERATURE: None, HEAT: "nonnegative", ENTHALPY: "nonnegative"},
            context="能流",
        ))
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setStyleSheet("color: #A6252C;")
        self.error.setWordWrap(True)
        self.error.hide()
        body.addWidget(self.error)
        actions = QHBoxLayout()
        add, remove = QPushButton("添加能流"), QPushButton("移除所选能流")
        remove.setToolTip("删除所选行的全部数据。")
        remove.setEnabled(False)
        self.table.currentCellChanged.connect(lambda row, *_: remove.setEnabled(row >= 0))
        add.clicked.connect(self.add)
        remove.clicked.connect(self.remove)
        actions.addWidget(add)
        actions.addWidget(remove)
        actions.addStretch()
        body.addLayout(actions)
        self.zeros = {}
        for key in COMPONENTS:
            box = QCheckBox(LABELS[key] + "无发生量（明确为0）")
            box.toggled.connect(self._changed)
            self.zeros[key] = box
            body.addWidget(box)
        self._refresh_columns()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_table()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "table") and event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._fit_table()

    def _changed(self, *_):
        self.error.hide()
        self.changed.emit()

    def _combo(self, row, col, options, callback):
        combo = WheelSafeComboBox()
        combo.setAccessibleName(self.table.horizontalHeaderItem(col).text())
        if col == ENERGY:
            combo.setAccessibleDescription("更改能源会清空该行数量和折标数据。")
        elif col == METHOD:
            combo.setAccessibleDescription("更改折标方式会清空该行折标数据。")
        elif col == UNIT:
            combo.setAccessibleDescription("更改单位可能清空不再适用的实测系数或低位热值及其来源。")
        combo.setToolTip(combo.accessibleDescription())
        for label, value in options:
            combo.addItem(display_unit(label) if col in (UNIT, COEFFICIENT_UNIT, HEAT_UNIT) else label, value)
        self.table.setCellWidget(row, col, combo)
        combo.currentIndexChanged.connect(callback)
        return combo

    def _row_for(self, energy):
        return next((row for row in range(self.table.rowCount())
                     if self.table.cellWidget(row, ENERGY) is energy), -1)

    def _choice(self, row, col):
        combo = self.table.cellWidget(row, col)
        return combo.currentData() if combo is not None else None

    def _method(self, row):
        return self._choice(row, METHOD) or _methods(self._choice(row, ENERGY))[0]

    def _text(self, row, col):
        return self.table.item(row, col).text().strip() or None

    def add(self):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col in _TEXT_FIELDS:
            item = QTableWidgetItem()
            if col == QUANTITY:
                item.setData(Qt.ItemDataRole.UserRole, uuid4().hex)
            self.table.setItem(row, col, item)
        self._combo(row, COMPONENT, [(LABELS[k], k) for k in COMPONENTS], self._changed)
        energy = self._combo(row, ENERGY, _ENERGY_OPTIONS, lambda *_: self._set_energy(energy))
        self._set_energy(energy)
        self.table.setCurrentCell(row, QUANTITY)

    def _set_energy(self, energy):
        row = self._row_for(energy)
        if row < 0:
            return
        self.table.item(row, QUANTITY).setText("")
        for col in (UNIT, METHOD):
            self.table.removeCellWidget(row, col)
        kind = energy.currentData()
        self._combo(row, UNIT, [(unit, unit) for unit in _quantity_units(kind)],
                    lambda _: self._update_measurement_units(self._row_for(energy)))
        methods = _methods(kind)
        if len(methods) > 1:
            self._combo(row, METHOD, [(_METHOD_NAMES[method], method) for method in methods],
                        lambda _: self._set_method(self._row_for(energy)))
        self._set_method(row)

    def _set_method(self, row):
        if row < 0:
            return
        method = self._method(row)
        active = _METHOD_FIELDS.get(method, ())
        for col in _TEXT_FIELDS[1:]:
            item = self.table.item(row, col)
            item.setText("")
            item.setFlags(_EDITABLE if col in active else Qt.NoItemFlags)
        for col in (COEFFICIENT_UNIT, NODE, HEAT_UNIT):
            self.table.removeCellWidget(row, col)
        if method == "steam_table":
            energy = self.table.cellWidget(row, ENERGY)
            options = [("填入表列节点…", None)] + [
                (f"{p} MPa / {t} ℃", (p, t)) for p, t, _, _ in _STEAM_TABLES[energy.currentData()]
            ]
            self._combo(row, NODE, options, lambda _: self._choose_node(energy))
        self._update_measurement_units(row)

    def _update_measurement_units(self, row):
        if row < 0:
            return
        unit = self._choice(row, UNIT)
        method = self._method(row)
        if method == "coefficient":
            options = [f"kgce/{unit}"]
            options.extend(f"kgce/{base}" for source, base, _ in _CONVERSIONS if unit == source)
            previous = self._choice(row, COEFFICIENT_UNIT)
            if previous not in options:
                self.table.item(row, COEFFICIENT).setText("")
                self.table.item(row, SOURCE).setText("")
            combo = self._combo(row, COEFFICIENT_UNIT, [(u, u) for u in options], self._changed)
            if previous in options:
                combo.setCurrentIndex(combo.findData(previous))
        if method == "heat":
            heat_unit = "kJ/m³" if unit == "m³" else "kJ/kg"
            if self._choice(row, HEAT_UNIT) != heat_unit:
                self.table.item(row, HEAT).setText("")
                self.table.item(row, SOURCE).setText("")
                self._combo(row, HEAT_UNIT, [(heat_unit, heat_unit)], self._changed)
        self._refresh_columns()
        self._changed()

    def _choose_node(self, energy):
        row = self._row_for(energy)
        if row < 0:
            return
        nodes = self.table.cellWidget(row, NODE)
        node = nodes.currentData()
        if node is not None:
            self.table.item(row, PRESSURE).setText(node[0])
            self.table.item(row, TEMPERATURE).setText(node[1])
            nodes.setCurrentIndex(0)

    def _refresh_columns(self):
        optional = {METHOD, *(col for columns in _METHOD_FIELDS.values() for col in columns)}
        visible = set()
        for row in range(self.table.rowCount()):
            visible.update(_METHOD_FIELDS.get(self._method(row), ()))
            if self.table.cellWidget(row, METHOD) is not None:
                visible.add(METHOD)
        for col in optional:
            self.table.setColumnHidden(col, col not in visible)
        self._fit_table()

    def _fit_table(self):
        header = self.table.horizontalHeader()
        widths = list(_COLUMN_WIDTHS)
        for row in range(self.table.rowCount()):
            row_height = 44
            for col in _COMBO_COLUMNS:
                combo = self.table.cellWidget(row, col)
                if combo is not None:
                    hint = combo.sizeHint()
                    widths[col] = max(widths[col], hint.width() + _CELL_INSETS)
                    row_height = max(row_height, hint.height() + _CELL_INSETS)
            self.table.setRowHeight(row, row_height)
        for col, width in enumerate(widths):
            if not self.table.isColumnHidden(col):
                self.table.setColumnWidth(col, max(width, header.sectionSizeHint(col)))

    def remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())
            self._refresh_columns()
            self._changed()

    def _fail(self, row, col, message):
        label = self.table.horizontalHeaderItem(col).text()
        message = f"能流第 {row + 1} 行 · {label}：{message}"
        self.error.setText(message)
        self.error.show()
        self.table.setCurrentCell(row, col)
        self.table.scrollTo(self.table.model().index(row, col))
        target = self.table.cellWidget(row, col) or self.table
        target.setFocus(Qt.OtherFocusReason)
        raise CokeCalculationError(message)

    def _number(self, row, col, *, nonnegative=False):
        try:
            value = _optional_number(self._text(row, col), self.table.horizontalHeaderItem(col).text())
        except ValueError as exc:
            self._fail(row, col, str(exc))
        if value is None:
            self._fail(row, col, "请填写数值")
        if nonnegative and value < 0:
            self._fail(row, col, "须大于或等于0")
        return value

    def collect(self):
        rows = []
        zeros = tuple(key for key, box in self.zeros.items() if box.isChecked())
        for row in range(self.table.rowCount()):
            method = self._method(row)
            active = _METHOD_FIELDS.get(method, ())
            component = self._choice(row, COMPONENT)
            energy = self._choice(row, ENERGY)
            if component in zeros:
                self._fail(row, COMPONENT, "同一分量已声明为0，请修改明细或取消零发生量声明")
            self._number(row, QUANTITY, nonnegative=True)
            for col in (COEFFICIENT, HEAT, ENTHALPY):
                if col in active:
                    self._number(row, col, nonnegative=True)
            if method == "steam_table":
                pressure = self._number(row, PRESSURE)
                temperature = self._number(row, TEMPERATURE)
                if find_steam_node(_STEAM_TABLES[energy], pressure, temperature) is None:
                    self._fail(row, NODE, "压力和温度未匹配表列节点，请选择表列节点或使用实测数据")
            rows.append(CokeFlow(
                self.table.item(row, QUANTITY).data(Qt.ItemDataRole.UserRole), component, energy,
                self._text(row, QUANTITY), self._choice(row, UNIT),
                measured_coefficient=self._text(row, COEFFICIENT) if COEFFICIENT in active else None,
                coefficient_unit=self._choice(row, COEFFICIENT_UNIT) if COEFFICIENT_UNIT in active else None,
                source=(self._text(row, SOURCE) or "") if SOURCE in active else "",
                pressure_mpa=self._text(row, PRESSURE) if PRESSURE in active else None,
                temperature_c=self._text(row, TEMPERATURE) if TEMPERATURE in active else None,
                measured_calorific_value=self._text(row, HEAT) if HEAT in active else None,
                calorific_value_unit=self._choice(row, HEAT_UNIT) if HEAT_UNIT in active else None,
                measured_enthalpy_kj_per_kg=self._text(row, ENTHALPY) if ENTHALPY in active else None,
            ))
        return rows, zeros
