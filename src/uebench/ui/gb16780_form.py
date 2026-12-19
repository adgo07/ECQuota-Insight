"""水泥原始明细表单；熟料配比辅助输入复用Domain。"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QListWidget, QListWidgetItem, QAbstractItemView, QMessageBox, QScrollArea,
)
from uebench.application.scientific_symbols import symbols_html
from .numeric_feedback import DecimalField, bind_decimal_columns, decimal_error
from uebench.application.reporting import _display_two_places
from .wheel_safe_combo import WheelSafeComboBox as QComboBox
from uebench.application.gb16780 import MODE_LABELS
from uebench.application.gb29446 import (
    GB29446_PERIOD_OPTIONS, encode_period_notes, decode_period_notes, period_year, valid_period_year,
)
from uebench.domain.gb16780 import (
    INPUTS, DEDUCTIONS, PRODUCT_ID, STANDARD_ID, RATIO_MODES,
    NodeError, clinker_ratio,
)
from uebench.domain.models import (
    CementFuelInput, CementLineInput, CementSharedEnergy, EvaluationRequest, InputMode, InputValue,
)


def mode_keys(mode):
    if mode == "purchased_clinker_grinding":
        return {"cement.production_t", "cement.preparation_electricity_kwh"}
    return {k for k in INPUTS if not (mode == "clinker_only" and k.startswith("cement."))}


@dataclass
class FormIssue:
    group: str
    message: str
    field: QWidget
    cell: tuple[int, int] | None = None

    def focus(self):
        if self.cell is not None:
            self.field.setCurrentCell(*self.cell)
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)
        parent = self.field.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(self.field, 12, 50)
                break
            parent = parent.parentWidget()


class FieldGroup(QGroupBox):
    def __init__(self, title, keys, changed):
        super().__init__(title)
        self.grid = QGridLayout(self)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(10)
        self.fields, self.labels = {}, {}
        self.active = set(keys)
        self.columns = 0
        for key in keys:
            name, unit, positive = INPUTS[key]
            label = name
            if key == "site.pressure_pa":
                label += "（海拔>1500m时填写）"
            elif key == "cement.clinker_percent":
                label += "（自动计算）"
            elif key not in DEDUCTIONS:
                label += " *"
            self.labels[key] = QLabel(symbols_html(f"{label}（{unit.replace('kWh', 'kW·h')}）"))
            self.labels[key].setTextFormat(Qt.TextFormat.RichText)
            self.labels[key].setWordWrap(True)
            domain = "positive" if positive else "nonnegative"
            field = DecimalField(name, domain=None if key == "site.altitude_m" else domain,
                                 required=key not in DEDUCTIONS and key != "site.pressure_pa")
            self.labels[key].setBuddy(field)
            field.setObjectName("cement_" + key.replace(".", "_"))
            if key in DEDUCTIONS:
                field.setPlaceholderText("若已扣除，则不填")
            field.textChanged.connect(lambda *_: changed())
            self.fields[key] = field
        self.reflow(1)

    def show_keys(self, keys):
        self.active = set(self.fields) & set(keys)
        self.reflow(self.columns or 1)
        self.setVisible(bool(self.active))

    def reflow(self, columns):
        self.columns = columns
        for key in self.fields:
            for widget in (self.labels[key], self.fields[key].feedback_widget):
                self.grid.removeWidget(widget)
                widget.setVisible(key in self.active)
        for index, key in enumerate(k for k in self.fields if k in self.active):
            row, col = divmod(index, columns)
            self.grid.addWidget(self.labels[key], row * 2, col)
            self.grid.addWidget(self.fields[key].feedback_widget, row * 2 + 1, col)
        for col in range(2):
            self.grid.setColumnStretch(col, 1 if col < columns else 0)
        self.setMinimumHeight(self.grid.sizeHint().height())

    def resizeEvent(self, event):
        columns = 2 if self.width() >= 700 else 1
        if columns != self.columns:
            self.reflow(columns)
        super().resizeEvent(event)


class FuelTable(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName("燃料消耗与低位发热量明细")
        self.table.setHorizontalHeaderLabels(["燃料名称", "消耗量（kg）", "低位发热量（kJ/kg）"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setMinimumHeight(150)
        self.table.setMaximumHeight(250)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(lambda *_: self.changed.emit())
        body.addWidget(self.table)
        body.addWidget(bind_decimal_columns(self.table, {1: "nonnegative", 2: "positive"}, context="燃料"))
        actions = QHBoxLayout()
        add, remove = QPushButton("添加燃料"), QPushButton("移除所选燃料")
        remove.setToolTip("删除所选行的全部数据。")
        remove.setEnabled(False)
        self.table.currentCellChanged.connect(lambda row, *_: remove.setEnabled(row >= 0))
        self.add_button = add
        add.clicked.connect(lambda: self.add())
        remove.clicked.connect(self.remove)
        actions.addWidget(add)
        actions.addWidget(remove)
        actions.addStretch()
        body.addLayout(actions)

    def add(self, fuel=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, value in enumerate((fuel.energy_name, fuel.mass_kg, fuel.low_calorific_value_kj_per_kg) if fuel else ("", "", "")):
            item = QTableWidgetItem("" if value is None else str(value))
            if col == 0:
                item.setData(Qt.ItemDataRole.UserRole, fuel.line_id if fuel else uuid4().hex)
            self.table.setItem(row, col, item)
        if fuel is None:
            self.table.setCurrentCell(row, 0)
        self.changed.emit()

    def remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.changed.emit()

    def issues(self, group, *, required):
        if required and self.table.rowCount() == 0:
            yield FormIssue(group, "缺少原始燃料明细；本期为零时请填写零用量。", self.add_button)
        for row in range(self.table.rowCount()):
            for col, domain in ((1, "nonnegative"), (2, "positive")):
                item = self.table.item(row, col)
                value = item.text().strip() if item else ""
                label = f"燃料第 {row + 1} 行 · {self.table.horizontalHeaderItem(col).text()}"
                message = decimal_error(value, label, domain=domain) if value else f"缺少{label}"
                if message:
                    yield FormIssue(group, message, self.table, (row, col))

    def collect(self):
        result = []
        for row in range(self.table.rowCount()):
            items = [self.table.item(row, col) for col in range(3)]
            text = [item.text().strip() if item else "" for item in items]
            # 用户确实添加但没填的一行保留缺失，不自动当成0。
            result.append(CementFuelInput(line_id=items[0].data(Qt.ItemDataRole.UserRole), energy_name=text[0] or "燃料",
                mass_kg=text[1] or None, low_calorific_value_kj_per_kg=text[2] or None))
        return result


class CementLineForm(QWidget):
    changed = Signal()
    removed = Signal(object)

    def __init__(self, number=1, line_id=None):
        super().__init__()
        self.line_id = line_id or uuid4().hex
        self._loading = False
        self._ratio_value = None
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        header = QGridLayout()
        self.name = QLineEdit(f"生产线{number}")
        name_label = QLabel("生产线名称")
        name_label.setBuddy(self.name)
        self.name.setAccessibleName(name_label.text())
        self.mode = QComboBox()
        mode_label = QLabel("生产方式")
        mode_label.setBuddy(self.mode)
        self.mode.setAccessibleName(mode_label.text())
        for key, label in MODE_LABELS.items():
            self.mode.addItem(label, key)
        remove = QPushButton("移除此线")
        remove.setToolTip("删除本线录入数据，并从共用系统的参与生产线中移除。")
        remove.clicked.connect(self._confirm_removal)
        header.addWidget(name_label, 0, 0)
        header.addWidget(mode_label, 0, 1)
        header.addWidget(self.name, 1, 0)
        header.addWidget(self.mode, 1, 1)
        header.addWidget(remove, 1, 2)
        header.setColumnStretch(0, 1)
        header.setColumnStretch(1, 2)
        body.addLayout(header)
        keygroups = (
            ("产量与修正", ("clinker.production_t", "cement.production_t", "cement.clinker_consumption_t", "cement.clinker_percent", "site.altitude_m", "site.pressure_pa")),
            ("熟料燃料参数", ("fuel.standard_coal_heat_kj_per_kgce",)),
            ("熟料用电与余热", ("clinker.electricity_kwh", "heat.generation_kwh", "heat.own_use_kwh")),
            ("窑系统分项扣除", DEDUCTIONS),
            ("水泥生产", tuple(k for k in INPUTS if k.startswith("cement.") and k not in {"cement.production_t", "cement.clinker_consumption_t", "cement.clinker_percent"})),
        )
        self.groups, self.fields = [], {}
        for title, keys in keygroups:
            group = FieldGroup(title, keys, self.changed.emit)
            self.groups.append(group)
            self.fields.update(group.fields)
            body.addWidget(group)
        self.ratio_controls = QWidget()
        ratio_layout = QVBoxLayout(self.ratio_controls)
        ratio_layout.setContentsMargins(0, 0, 0, 0)
        self.ratio_notice = QLabel()
        self.ratio_notice.setWordWrap(True)
        self.ratio_notice.hide()
        ratio_layout.addWidget(self.ratio_notice)
        body.insertWidget(2, self.ratio_controls)
        ratio_help = "按生产水泥消耗的熟料总量 ÷ 水泥总产量 × 100 计算。"
        ratio = self.fields["cement.clinker_percent"]
        ratio.setToolTip(ratio_help)
        ratio.setAccessibleDescription(ratio_help)
        for key in ("cement.production_t", "cement.clinker_consumption_t", "cement.clinker_percent"):
            self.fields[key].textChanged.connect(self._refresh_ratio)
        self.fuels = FuelTable()
        self.groups[1].grid.addWidget(self.fuels, 2, 0, 1, 2)
        self.fuels.changed.connect(self.changed.emit)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.name.textChanged.connect(lambda *_: self.changed.emit())
        self._mode_changed()

    def _confirm_removal(self):
        if QMessageBox.question(
            self, "移除生产线",
            "移除后将删除本线录入数据，并从共用系统的参与生产线中移除本线。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self.removed.emit(self)

    def _mode_changed(self):
        keys = mode_keys(self.mode.currentData())
        for group in self.groups:
            group.show_keys(keys)
        self._refresh_ratio()
        self.changed.emit()

    def _refresh_ratio(self, *_):
        if self._loading:
            return
        applicable = self.mode.currentData() in RATIO_MODES
        field = self.fields["cement.clinker_percent"]
        field.setReadOnly(True)
        notice = ""
        self._ratio_value = None
        if applicable:
            inputs = {k: InputValue(value=self.fields[k].text().strip(), unit=INPUTS[k][1])
                      for k in ("cement.production_t", "cement.clinker_consumption_t")}
            text = ""
            if all(value.value for value in inputs.values()):
                try:
                    self._ratio_value = clinker_ratio(inputs)
                    text = _display_two_places(self._ratio_value)
                except NodeError as exc:
                    notice = str(exc)
            field.blockSignals(True)
            field.setText(text)
            field.blockSignals(False)
        field.setToolTip(f"完整计算值：{self._ratio_value} %" if self._ratio_value is not None
                         else "按生产水泥消耗的熟料总量 ÷ 水泥总产量 × 100 计算。")
        self.ratio_notice.setText(symbols_html(notice))
        self.ratio_notice.setTextFormat(Qt.TextFormat.RichText)
        self.ratio_notice.setVisible(bool(notice))
        self.ratio_controls.setVisible(bool(notice))
        self.changed.emit()

    def collect(self):
        mode = self.mode.currentData()
        inputs = {key: InputValue(value=self.fields[key].text().strip(), unit=INPUTS[key][1])
                  for key in mode_keys(mode) if key != "cement.clinker_percent" and self.fields[key].text().strip()}
        if self._ratio_value is not None:
            inputs["cement.clinker_percent"] = InputValue(value=str(self._ratio_value), unit="%")
        return CementLineInput(line_id=self.line_id, line_name=self.name.text().strip() or "生产线",
            production_mode=mode, clinker_ratio_mode="automatic",
            inputs=inputs,
            fuels=self.fuels.collect() if mode != "purchased_clinker_grinding" else [])

    def load(self, line):
        self._loading = True
        self.name.setText(line.line_name)
        self.mode.setCurrentIndex(self.mode.findData(line.production_mode))
        # 新建表单按原始数量计算；历史详情另走保存快照只读路径。
        for field in self.fields.values():
            field.clear()
        self.fuels.table.setRowCount(0)
        for key, value in line.inputs.items():
            if key in self.fields:
                self.fields[key].setText("" if value.value is None else str(value.value))
        for fuel in line.fuels:
            self.fuels.add(fuel)
        self._loading = False
        self._refresh_ratio()


class SharedEnergyForm(QGroupBox):
    changed = Signal()
    removed = Signal(object)

    def __init__(self, lines, shared=None):
        super().__init__("共用系统用量")
        self.shared_id = shared.shared_id if shared else uuid4().hex
        self.lines = lines
        body = QVBoxLayout(self)
        top = QHBoxLayout()
        self.target = QComboBox()
        target_label = QLabel("分摊项目")
        target_label.setBuddy(self.target)
        self.target.setAccessibleName(target_label.text())
        for key, label in (("clinker_electricity", "熟料综合用电"), ("clinker_fuel", "熟料原始燃料"), ("cement_auxiliary", "水泥辅助用电"), ("cement_preparation", "水泥制备工段用电")):
            self.target.addItem(label, key)
        remove = QPushButton("移除此共用量")
        remove.setToolTip("删除本项用量及参与生产线的选择。")
        remove.clicked.connect(self._confirm_removal)
        top.addWidget(target_label)
        top.addWidget(self.target, 1)
        top.addWidget(remove)
        body.addLayout(top)
        self.participants = QListWidget()
        self.participants.setAccessibleName("参与分摊的生产线")
        self.participants.setMaximumHeight(130)
        self.participants.setMinimumHeight(85)
        participants_label = QLabel("参与生产线（按相应产品产量分摊）")
        participants_label.setBuddy(self.participants)
        body.addWidget(participants_label)
        body.addWidget(self.participants)
        self.amount_label = QLabel("共用电量（kW·h）")
        self.amount = DecimalField("共用电量", domain="nonnegative", required=True)
        self.amount_label.setBuddy(self.amount)
        self.fuels = FuelTable()
        body.addWidget(self.amount_label)
        body.addWidget(self.amount.feedback_widget)
        body.addWidget(self.fuels)
        self.target.currentIndexChanged.connect(self.refresh_lines)
        self.amount.textChanged.connect(lambda *_: self.changed.emit())
        self.participants.itemChanged.connect(lambda *_: self.changed.emit())
        self.fuels.changed.connect(self.changed.emit)
        if shared:
            self.target.setCurrentIndex(self.target.findData(shared.target))
            if shared.amount:
                self.amount.setText("" if shared.amount.value is None else str(shared.amount.value))
            for fuel in shared.fuels:
                self.fuels.add(fuel)
        self.refresh_lines(selected=set(shared.line_ids) if shared else set())

    def _confirm_removal(self):
        if QMessageBox.question(
            self, "移除共用系统用量", "移除后将删除本项用量及参与生产线的选择。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self.removed.emit(self)

    def refresh_lines(self, _index=0, selected=None):
        if selected is None:
            selected = {self.participants.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.participants.count()) if self.participants.item(i).checkState() == Qt.CheckState.Checked}
        self.participants.blockSignals(True)
        self.participants.clear()
        clinker = self.target.currentData() in {"clinker_fuel", "clinker_electricity"}
        for line in self.lines():
            mode = line.mode.currentData()
            if (clinker and mode == "purchased_clinker_grinding") or (not clinker and mode == "clinker_only"):
                continue
            item = QListWidgetItem(line.name.text() or "生产线")
            item.setData(Qt.ItemDataRole.UserRole, line.line_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if line.line_id in selected else Qt.CheckState.Unchecked)
            self.participants.addItem(item)
        self.participants.blockSignals(False)
        fuel = self.target.currentData() == "clinker_fuel"
        self.fuels.setVisible(fuel)
        self.amount.feedback_widget.setVisible(not fuel)
        self.amount_label.setVisible(not fuel)
        self.changed.emit()

    def collect(self):
        ids = [self.participants.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.participants.count()) if self.participants.item(i).checkState() == Qt.CheckState.Checked]
        if not ids:
            self.participants.setFocus()
            raise ValueError("请选择共用系统参与生产线。")
        fuel = self.target.currentData() == "clinker_fuel"
        return CementSharedEnergy(shared_id=self.shared_id, target=self.target.currentData(), line_ids=ids,
            amount=None if fuel else InputValue(value=self.amount.text().strip() or None, unit="kWh"),
            fuels=self.fuels.collect() if fuel else [])


class CementForm(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        self.period_layout = header = QGridLayout()
        self.organization = QLineEdit()
        organization_label = QLabel("企业名称")
        organization_label.setBuddy(self.organization)
        self.organization.setAccessibleName(organization_label.text())
        self.period = QComboBox()
        period_label = QLabel("统计期")
        period_label.setBuddy(self.period)
        self.period.setAccessibleName(period_label.text())
        self.period.addItems(GB29446_PERIOD_OPTIONS)
        self.custom_period = QLineEdit()
        self.custom_period_label = QLabel("自定义统计期")
        self.custom_period_label.setBuddy(self.custom_period)
        self.custom_period.setAccessibleName(self.custom_period_label.text())
        header.addWidget(organization_label, 0, 0)
        self.year = QLineEdit(str(date.today().year))
        self.year.setAccessibleName("统计年度")
        year_label = QLabel("统计年度")
        year_label.setBuddy(self.year)
        header.addWidget(year_label, 0, 1)
        header.addWidget(self.year, 1, 1)
        header.addWidget(period_label, 0, 2)
        header.addWidget(self.custom_period_label, 0, 3)
        header.addWidget(self.organization, 1, 0)
        header.addWidget(self.period, 1, 2)
        header.addWidget(self.custom_period, 1, 3)
        header.setColumnStretch(0, 2)
        header.setColumnStretch(1, 1)
        header.setColumnStretch(2, 1)
        body.addLayout(header)
        self.line_container = QVBoxLayout()
        self.shared_container = QVBoxLayout()
        body.addLayout(self.line_container)
        add = QPushButton("添加生产线")
        self.add_line_button = add
        add.clicked.connect(lambda: self.add_line())
        body.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)
        body.addLayout(self.shared_container)
        shared = QPushButton("添加共用系统用量")
        shared.clicked.connect(lambda: self.add_shared())
        body.addWidget(shared, 0, Qt.AlignmentFlag.AlignLeft)
        hint = QLabel("熟料自产产量与生产水泥消耗的熟料量分别填写；共用量仅在共用系统中填写一次。")
        hint.setWordWrap(True)
        body.addWidget(hint)
        self.lines, self.shared = [], []
        self.organization.textChanged.connect(lambda *_: self.changed.emit())
        self.year.textChanged.connect(lambda *_: self.changed.emit())
        self.period.currentTextChanged.connect(self._period_changed)
        self.custom_period.textChanged.connect(lambda *_: self.changed.emit())
        self._period_changed()
        self.add_line()

    def _period_changed(self, *_):
        custom = self.period.currentText() == "自定义"
        self.custom_period_label.setVisible(custom)
        self.custom_period.setVisible(custom)
        self.period_layout.setColumnStretch(3, int(custom))
        self.changed.emit()

    def add_line(self, line=None):
        widget = CementLineForm(len(self.lines) + 1, line.line_id if line else None)
        if line:
            widget.load(line)
        self.lines.append(widget)
        self.line_container.addWidget(widget)
        widget.changed.connect(self._line_changed)
        widget.removed.connect(self.remove_line)
        self._line_changed()
        return widget

    def remove_line(self, widget):
        self.lines.remove(widget)
        self.line_container.removeWidget(widget)
        widget.deleteLater()
        self._line_changed()

    def _line_changed(self):
        for shared in self.shared:
            shared.refresh_lines()
        self.changed.emit()

    def add_shared(self, value=None):
        widget = SharedEnergyForm(lambda: self.lines, value)
        self.shared.append(widget)
        self.shared_container.addWidget(widget)
        widget.changed.connect(self.changed.emit)
        widget.removed.connect(self.remove_shared)
        self.changed.emit()

    def remove_shared(self, widget):
        self.shared.remove(widget)
        self.shared_container.removeWidget(widget)
        widget.deleteLater()
        self.changed.emit()

    def validation_issues(self):
        """定位当前表单适用输入；完整性和正式判级仍以应用层为准。"""
        if not self.organization.text().strip():
            yield FormIssue("基本信息", "请填写企业名称。", self.organization)
        if not valid_period_year(self.year.text().strip()):
            yield FormIssue("基本信息", "请填写四位统计年度。", self.year)
        if self.period.currentText() == "自定义" and not self.custom_period.text().strip():
            yield FormIssue("基本信息", "请填写自定义统计期。", self.custom_period)
        if not self.lines:
            yield FormIssue("生产线", "请至少添加一条生产线。", self.add_line_button)
        shared_fuel_lines = set()
        for index, shared in enumerate(self.shared, 1):
            group = f"共用系统 {index} · {shared.target.currentText()}"
            selected = [shared.participants.item(i).data(Qt.ItemDataRole.UserRole)
                        for i in range(shared.participants.count())
                        if shared.participants.item(i).checkState() == Qt.CheckState.Checked]
            if not selected:
                yield FormIssue(group, "请选择参与分摊的生产线。", shared.participants)
            if shared.target.currentData() == "clinker_fuel":
                shared_fuel_lines.update(selected)
                yield from shared.fuels.issues(group, required=True)
            elif message := shared.amount.check_on_submit():
                yield FormIssue(group, message, shared.amount)
        for line in self.lines:
            name = line.name.text().strip() or "生产线"
            for group in line.groups:
                for key, field in group.fields.items():
                    if key not in group.active or field.isReadOnly():
                        continue
                    if key == "site.pressure_pa":
                        altitude = line.fields["site.altitude_m"]
                        requires_pressure = False
                        if altitude.text().strip() and not altitude.validate_value(altitude.text()):
                            requires_pressure = Decimal(altitude.text().strip()) > 1500
                        field.required = requires_pressure
                        if not requires_pressure:
                            field.refresh_feedback(complete=True)
                            continue
                    if message := field.check_on_submit():
                        yield FormIssue(f"{name} · {group.title()}", message, field)
            if line.mode.currentData() != "purchased_clinker_grinding":
                yield from line.fuels.issues(f"{name} · 原始燃料", required=line.line_id not in shared_fuel_lines)

    def collect(self, selection_mode):
        organization = self.organization.text().strip()
        if not organization:
            self.organization.setFocus()
            raise ValueError("请填写企业名称。")
        year = self.year.text().strip()
        if not valid_period_year(year):
            self.year.setFocus()
            raise ValueError("请填写四位统计年度。")
        if not self.lines:
            raise ValueError("请至少添加一条生产线。")
        if self.period.currentText() == "自定义" and not self.custom_period.text().strip():
            self.custom_period.setFocus()
            raise ValueError("请填写自定义统计期。")
        try:
            notes = encode_period_notes(self.period.currentText(), self.custom_period.text(), "", year=year)
        except ValueError:
            self.custom_period.setFocus()
            raise
        return EvaluationRequest(evaluation_date=date.today(), standard_id=STANDARD_ID, product_id=PRODUCT_ID,
            selection_mode=selection_mode, input_mode=InputMode.DETAIL, inputs={},
            organization_name=organization,
            notes=notes,
            cement_lines=[line.collect() for line in self.lines], cement_shared_energy=[shared.collect() for shared in self.shared])

    def load(self, request):
        for widget in self.lines + self.shared:
            widget.setParent(None)
            widget.deleteLater()
        self.lines, self.shared = [], []
        self.organization.setText(request.organization_name or "")
        self.year.setText(period_year(request.notes))
        code, custom, _ = decode_period_notes(request.notes)
        self.period.setCurrentText(code)
        self.custom_period.setText(custom)
        for line in request.cement_lines:
            self.add_line(line)
        for shared in request.cement_shared_energy:
            self.add_shared(shared)
