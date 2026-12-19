"""产业标准按指标试算；快照可独立保存、查看及导出。"""
from decimal import Decimal, DecimalException, localcontext
from functools import partial
from hashlib import sha256
import re
from pathlib import Path

from PySide6.QtCore import QEvent, QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QButtonGroup, QRadioButton, QMessageBox, QPushButton, QScrollArea, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from uebench.application.industry_benchmark import STANDARDS, TRIAL_USE_NOTE, IndustrySnapshot, adapter_for, assess, edition_notice, context_fields, load_rules, product_groups
from uebench.domain.models import CEMENT_STANDARD_ID, parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE
from uebench.application.scientific_symbols import display_unit
from uebench.application.benchmark_display import result_tone, threshold_gap
from uebench.application.industry_display import phosphate_note, compact_actual, group_label, result_summary, silicon_batches, trial_limits
from uebench.application.management_records import trial_read_error
from uebench.domain.basic_parameters import is_blank
from uebench.domain.nx15 import scale_detail_quantity
from uebench.domain.nx15.reporting_period import date_range
from uebench.domain.trial_basic_inputs import basic_recipe, derive_entry, reference_kinds
from .basic_parameters import BasicParameterControl
from .industry_share_inputs import build_share_inputs, read_share_inputs, share_condition_keys, share_uses_percent
from .result_checks import CEMENT_CHECK, quantity_check
from .numeric_feedback import DecimalField
from .wheel_safe_combo import WheelSafeComboBox


def note(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def add_calculation_actions(layout, run, open_saved):
    layout.addWidget(note(TRIAL_USE_NOTE))
    actions = QHBoxLayout()
    history = QPushButton("打开已保存试算")
    history.clicked.connect(open_saved)
    actions.addWidget(history)
    actions.addStretch()
    calculate = QPushButton("计算并查看结果")
    calculate.setProperty("role", "primary")
    history.setAutoDefault(False)
    calculate.setAutoDefault(False)
    calculate.clicked.connect(run)
    actions.addWidget(calculate)
    layout.addLayout(actions)
    return history, calculate


def _input_form():
    form = QFormLayout()
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    return form


def field(form, label):
    editor = QLineEdit()
    editor.setAccessibleName(label)
    caption = QLabel(label)
    caption.setBuddy(editor)
    form.addRow(caption, editor)
    return editor


def direct_input_hint(unit):
    unit = display_unit(unit)
    numerator, separator, denominator = unit.partition("/")
    alternates = {
        "kW·h": "1 MW·h = 1000 kW·h",
        "kgce": "kgce 为千克标准煤，tce 为吨标准煤，1 tce = 1000 kgce",
        "tce": "tce 为吨标准煤，1 tce = 1000 kgce",
    }
    if separator and numerator in alternates:
        hint = f"按 {unit} 填写。{alternates[numerator]}。"
        if denominator == "t":
            hint += "产量按吨统计。"
        return hint
    return f"按 {unit} 填写已核定的单位指标。"


def silicon_batch_table(batches):
    table = QTableWidget(len(batches), 3)
    table.setAccessibleName("硅铁分批数据")
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().hide()
    table.setHorizontalHeaderLabels(("批次", "实际硅含量（%）", "合格实物产量（t）"))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    for row, (assay, quantity) in enumerate(batches):
        for column, text in enumerate((str(row + 1), assay, quantity)):
            table.setItem(row, column, QTableWidgetItem(text))
    table.setFixedHeight(table.horizontalHeader().sizeHint().height()
                         + min(len(batches), 5) * table.verticalHeader().defaultSectionSize() + 2)
    return table


def decimal_field(form, label, **rules):
    editor = DecimalField(label, **rules)
    caption = QLabel(display_unit(label))
    caption.setBuddy(editor)
    form.addRow(caption, editor.feedback_widget)
    return editor


def input_field(form, label, choices, **rules):
    if not choices:
        return decimal_field(form, label, **rules)
    editor = WheelSafeComboBox()
    caption = label.split("（")[0]
    editor.setAccessibleName(caption)
    editor.setPlaceholderText("请选择")
    for value, title in choices:
        editor.addItem(title, value)
    editor.setCurrentIndex(-1)
    form.addRow(caption, choice_widget(editor))
    return editor


class _ChoicePanel(QWidget):
    def eventFilter(self, selector, event):
        if event.type() == QEvent.Type.EnabledChange:
            for button in self.group.buttons():
                button.setEnabled(selector.isEnabled())
        return super().eventFilter(selector, event)


def choice_widget(selector):
    """少量选项直接展示。保留选择模型，供保存、回填和字段联动共用。"""
    if not 2 <= selector.count() <= 3:
        return selector
    panel = _ChoicePanel()
    choices = QVBoxLayout(panel)
    choices.setContentsMargins(0, 0, 0, 0)
    group = QButtonGroup(panel)
    panel.group = group
    selector.setParent(panel)
    selector.feedback_widget = panel
    selector.installEventFilter(panel)
    selector.hide()
    for index in range(selector.count()):
        button = QRadioButton(selector.itemText(index))
        group.addButton(button, index)
        choices.addWidget(button)
        button.setChecked(index == selector.currentIndex())
    group.idClicked.connect(selector.setCurrentIndex)

    def sync(index):
        group.setExclusive(index >= 0)
        for i, button in enumerate(group.buttons()):
            button.setChecked(i == index)
        group.setExclusive(True)

    selector.currentIndexChanged.connect(sync)
    selector.setFocusProxy(group.button(0))
    panel.setFocusProxy(group.button(0))
    return panel


def record_filename(record, extension):
    if extension == "docx":
        from uebench.application.management_records import trial_report_number
        from uebench.application.reporting import report_filename
        return report_filename(trial_report_number(record), record.organization, record.standard_number, record.period)
    parts = [record.organization, record.period, record.standard_number, "试算"]
    stem = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", part).strip()[:48]
                    for part in parts if part.strip())
    return f"{stem}.{extension}"


def input_value(editor):
    if isinstance(editor, WheelSafeComboBox):
        return editor.currentData() or ""
    return editor.text().strip()


def matches_conditions(conditions):
    for editor, operator, threshold in conditions:
        try:
            value = parse_decimal(input_value(editor), field_name=editor.accessibleName())
        except ValueError:
            return False
        if operator == "eq":
            if value != threshold:
                return False
        elif operator == "gt":
            if value <= threshold:
                return False
        else:
            raise ValueError(f"未知字段条件：{operator}")
    return True


class TrialDialog(QDialog):
    """试算页共用的历史文件入口和关闭保护。"""

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(self.focusWidget(), QLineEdit):
            self.focusNextChild()
            return
        super().keyPressEvent(event)

    def has_unsaved_inputs(self):
        raise NotImplementedError

    def confirm_discard(self, message):
        return QMessageBox.question(
            self, "放弃未保存的录入？", message,
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Discard

    def reject(self):
        if not self.isVisible() or not self.has_unsaved_inputs() or self.confirm_discard("关闭后会丢弃本次未保存的录入。"):
            super().reject()

    def open_saved(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开试算记录", "", "试算记录 (*.json)")
        if path:
            try:
                record = IndustrySnapshot.model_validate_json(Path(path).read_bytes())
                record.require_product_scope()
                ResultDialog(record, self.writer, self).exec()
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "无法读取试算记录", trial_read_error(exc))


class IndustryDialog(TrialDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard = standard
        self.writer = writer
        self.groups = product_groups(load_rules(standard)[0])
        self.setWindowTitle(f"{standard.number} · 指标试算")
        self.resize(740, 650)
        layout = QVBoxLayout(self)
        title = note(standard.title)
        title.setProperty("class", "sectionTitle")
        layout.addWidget(title)
        if notice := edition_notice(standard):
            layout.addWidget(note(notice))
        form = _input_form()
        self.group_names = {key: group_label(rows) for key, rows in self.groups.items()}
        self.search = None
        self.search_status = note("")
        self.search_status.hide()
        if len(self.groups) > 6:
            self.search = field(form, "搜索产品 / 工艺")
            self.search.setPlaceholderText("按标准中的产品、工序或规格搜索")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self.filter_groups)
            form.addRow(self.search_status)
        self.product = WheelSafeComboBox()
        self.product.setAccessibleName("产品 / 工艺")
        for key, name in self.group_names.items():
            self.product.addItem(name, key)
        if len(self.groups) > 1:
            self.product.setPlaceholderText("请选择产品及工艺档位")
            self.product.setCurrentIndex(-1)
        form.addRow("产品 / 工艺", choice_widget(self.product))
        self.copy_materials = QPushButton("复制企业资料清单")
        self.copy_materials.clicked.connect(self.copy_material_list)
        form.addRow("", self.copy_materials)
        self.organization = field(form, "企业名称（必填）")
        self.period = field(form, "统计期（必填）")
        self.period.setPlaceholderText("例如 2025年、2025-09 或 2025年第三季度")
        layout.addLayout(form)
        self.scroll = QScrollArea()
        self.scroll.setAccessibleName("试算输入")
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.error = note("")
        layout.addWidget(self.error)
        self.trial_actions = add_calculation_actions(layout, self.run, self.open_saved)
        self.saved_form = None
        self.product.currentIndexChanged.connect(self.change_group)
        self.build_fields()

    def copy_material_list(self):
        group = self.product.currentData()
        if group is None:
            return
        adapter = adapter_for(self.standard.id)
        lines = [self.standard.number + " " + self.standard.title, self.product.currentText(),
                 "请注明企业名称、统计期，并按同期、同一产品和工艺边界填报。"]
        for row in self.groups[group]:
            key = row["key"]
            lines.extend(["", row["metric"] + "（" + row["unit"] + "）", row["basis"]])
            conditions = context_fields(adapter, self.standard.id, key)
            if conditions:
                lines.append("适用工况：" + "、".join(label for _, label in conditions))
            if "extra_per_count" in row:
                lines.append(row["count_label"])
            details = adapter.fields(self.standard.id, key)
            if details:
                lines.append("已有核定单位指标可直接填报；按明细计算时，请提供适用项目：")
                lines.extend("· " + label for _, label in details)
            if self.standard.id == "gb-21341-2022" and key.startswith("ferrosilicon-"):
                lines.append("多批硅铁可逐批提供实际硅含量（%）和合格实物产量（t）。")
        QApplication.clipboard().setText("\n".join(lines))
        self.copy_materials.setText("已复制企业资料清单")

    def keyPressEvent(self, event):
        # 在检索框回车时继续选择工艺，避免误触对话框的默认计算按钮。
        if (self.search is not None and self.search.hasFocus()
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            if self.product.count():
                self.product.setFocus()
                self.product.showPopup()
            event.accept()
            return
        super().keyPressEvent(event)

    def filter_groups(self, text):
        tokens = text.casefold().split()
        matches = [(key, name) for key, name in self.group_names.items()
                   if all(token in name.casefold() for token in tokens)]
        with QSignalBlocker(self.product):
            self.product.clear()
            for key, name in matches:
                self.product.addItem(name, key)
            self.product.setCurrentIndex(self.product.findData(self.active_group))
        self.search_status.setText(
            f"找到 {len(matches)} 项" if matches else "未找到匹配项，请换用标准中的产品或工序名称。"
        )
        self.search_status.setVisible(bool(tokens))
        self.copy_materials.setEnabled(self.product.currentData() is not None)
        hidden_group = self.product.currentData() != self.active_group
        self.scroll.setEnabled(not hidden_group)
        if hidden_group:
            self.error.setText("当前筛选未显示原工艺。清空筛选可继续录入。")
        else:
            self.error.clear()

    def change_group(self, _index):
        if self.product.currentData() == self.active_group:
            return
        if self.isVisible() and self.has_unsaved_inputs(include_identity=False):
            if not self.confirm_discard("切换工艺会丢弃当前工艺的录入数据。"):
                if self.search is not None and self.product.findData(self.active_group) < 0:
                    self.search.clear()
                with QSignalBlocker(self.product):
                    self.product.setCurrentIndex(self.product.findData(self.active_group))
                return
        self.build_fields()

    def form_data(self):
        editors = [editor for actual, count, _, detail in self.editors.values()
                   for editor in (actual, count, *detail.values()) if editor is not None]
        editors.extend(editor for inputs in self.conditions.values() for editor in inputs.values())
        editors.extend(self.extra_draft_editors)
        return (
            self.active_group,
            (self.organization.text().strip(), self.period.text().strip()),
            tuple(input_value(editor) for editor in dict.fromkeys(editors)),
            tuple(switch.isChecked() for switch in self.draft_modes),
            tuple(control.rows() for control in self.basic_controls.values()),
        )

    def has_unsaved_inputs(self, *, include_identity=True):
        current = self.form_data()
        if current == self.saved_form:
            return False
        _, identity, values, _, basic = current
        return any(values) or any(basic) or (include_identity and any(identity))

    def build_fields(self):
        self.scroll.setEnabled(True)
        pane = QWidget()
        layout = QVBoxLayout(pane)
        self.editors = {}
        self.error.clear()
        adapter = adapter_for(self.standard.id)
        group = self.product.currentData()
        self.active_group = group
        reminder = phosphate_note(self.standard.id, (row["label"] for row in self.groups.get(group, [])))
        if reminder:
            layout.addWidget(note(reminder))
        self.extra_draft_editors = []
        self.draft_modes = []
        self.copy_materials.setEnabled(group is not None)
        self.copy_materials.setText("复制企业资料清单")
        shared_fields = getattr(adapter, "shared_fields", None)
        shared_keys = set(shared_fields(self.standard.id, group)) if shared_fields and group is not None else set()
        shared_form = _input_form()
        layout.addLayout(shared_form)
        shared_inputs = {}
        field_rows = {}
        self.dependencies = {}
        self.detail_variants = {}
        rules_for = getattr(adapter, "field_rules", None)
        series_for = getattr(adapter, "detail_series", None)
        self.conditions = {}
        self.basic_controls = {}
        self.share_inputs = {}
        shared_panels = {}
        share_editors = set()
        separate_controls = {}
        self.derived_inputs = {}
        condition_inputs = {}
        if group is None:
            layout.addWidget(note("选择产品 / 工艺后填写试算数据。"))
        for row in self.groups.get(group, []):
            heading = note(row["metric"])
            heading.setProperty("class", "sectionTitle")
            layout.addWidget(heading)
            adjustable = "extra_per_count" in row or bool(context_fields(adapter, self.standard.id, row["key"]))
            limits = trial_limits(row["limits"], row.get("comparison", "lte"), row.get("criterion"))
            layout.addWidget(note(f"{'基准限额' if adjustable else '限额'}（{display_unit(row['unit'])}）　{limits}"))
            basis = note(f"{row['reference']}　{row['basis']}")
            basis.hide()
            disclosure = QCheckBox("查看统计口径与依据")
            disclosure.setAccessibleName(f"查看统计口径与依据：{row['metric']}")
            disclosure.toggled.connect(basis.setVisible)
            layout.addWidget(disclosure)
            layout.addWidget(basis)
            form = _input_form()
            layout.addLayout(form)
            minimum = None if row.get("allow_negative") else Decimal(row.get("minimum_actual", "0"))
            actual = decimal_field(form, f"{row['metric']}（{row['unit']}）", minimum=minimum, required=True)
            hint = direct_input_hint(row["unit"])
            actual.setToolTip(hint)
            actual.setPlaceholderText(f"按 {display_unit(row['unit'])} 填写")
            if self.standard.id == "gb-29141-2012" and row["key"].startswith("sulfur-") and row.get("allow_negative"):
                actual.setPlaceholderText("例如 -120")
                form.addRow("", note("净能耗按输入能源减实际输出能源计算，负值表示实际输出大于输入。"))
            count = None
            if "extra_per_count" in row:
                count = decimal_field(form, row["count_label"], minimum=Decimal(row["count_base"]),
                                      integral=not row.get("count_fractional"), required=True)
            self.conditions[row["key"]] = {}
            for key, label in context_fields(adapter, self.standard.id, row["key"]):
                if (key, label) not in condition_inputs:
                    option_provider = getattr(adapter, "context_options", None)
                    choices = option_provider(self.standard.id, row["key"], key) if option_provider else []
                    rules = rules_for(self.standard.id, row["key"], key, "context") if rules_for else {}
                    condition_inputs[key, label] = input_field(form, label, choices, **rules)
                    field_rows[condition_inputs[key, label]] = form
                self.conditions[row["key"]][key] = condition_inputs[key, label]
            context = self.conditions[row["key"]]
            self.share_inputs[row["key"]] = build_share_inputs(self.standard.id, row["key"], form, context, shared_panels)
            share_editors.update(context[k] for k in share_condition_keys(self.standard.id, row["key"]))
            bindings = getattr(adapter, "detail_from_conditions", None)
            self.derived_inputs[row["key"]] = bindings(self.standard.id, row["key"]) if bindings else {}
            details = adapter.fields(self.standard.id, row["key"])
            switch = QCheckBox("从明细计算" + row["metric"])
            detail_inputs = {}
            if details:
                form.addRow(switch)
                self.draft_modes.append(switch)
                detail_form = _input_form()
                detail_panel = QWidget()
                detail_panel.setLayout(detail_form)
                layout.addWidget(detail_panel)
                option_provider = getattr(adapter, "detail_options", None)
                for key, label in details:
                    if key in self.derived_inputs[row["key"]]:
                        continue
                    choices = option_provider(self.standard.id, row["key"], key) if option_provider else []
                    rules = dict(rules_for(self.standard.id, row["key"], key, "detail")) if rules_for else {}
                    if series_for and series_for(self.standard.id, row["key"], key):
                        rules["series"] = True
                    if key in shared_keys:
                        if key not in shared_inputs:
                            shared_inputs[key] = input_field(shared_form, label, choices, **rules)
                            field_rows[shared_inputs[key]] = shared_form
                        detail_inputs[key] = shared_inputs[key]
                    else:
                        detail_inputs[key] = input_field(detail_form, label, choices, **rules)
                        field_rows[detail_inputs[key]] = detail_form
                variants_for = getattr(adapter, "detail_variants", None)
                variants = variants_for(self.standard.id, row["key"]) if variants_for else ()
                if variants:
                    selector = WheelSafeComboBox()
                    selector.setAccessibleName("产量填报方式")
                    selector.setPlaceholderText("请选择产量填报方式")
                    for title, keys in variants:
                        selector.addItem(title, tuple(keys))
                    selector.setCurrentIndex(-1)
                    detail_form.insertRow(0, "产量填报方式", choice_widget(selector))
                    variant_keys = {k for _, keys in variants for k in keys}
                    self.detail_variants[row["key"]] = selector, variant_keys

                detail_panel.hide()
                switch.toggled.connect(detail_panel.setVisible)
                switch.toggled.connect(lambda on, f=form, a=actual.feedback_widget: f.setRowVisible(a, not on))
            self.editors[row["key"]] = (actual, count, switch, detail_inputs)
        depends = getattr(adapter, "field_dependencies", None)
        drivers = set()
        linked_controls = {}
        for row_key, (_, _, _, details) in self.editors.items():
            for kind, inputs in (("context", self.conditions[row_key]), ("detail", details)):
                for key, editor in inputs.items():
                    if editor not in self.basic_controls and editor not in share_editors:
                        recipe = basic_recipe(self.standard.id, row_key, kind, key, editor.accessibleName())
                        if recipe is not None:
                            bindings = []
                            control = BasicParameterControl(editor, editor.accessibleName(), recipe,
                                                           source_value=partial(self._basic_source_value, bindings))
                            if self.standard.id == "gb-21341-2022" and row_key.startswith("ferrosilicon-") and key == "composition":
                                control.button.setText("按各批硅含量和产量折算")
                                output = details["output"]
                                output.setPlaceholderText("按批折算时自动汇总各批产量")
                                control.rowsChanged.connect(partial(self.refresh_batch_output, row_key, control, output))
                            self.basic_controls[editor] = control
                            if any(column.reference is not None for column in recipe.inputs):
                                linked_controls[editor] = bindings
                            if isinstance(editor, DecimalField):
                                editor.feedback_widget.layout().addWidget(control)
                            else:
                                field_rows[editor].addRow(control)
                                separate_controls[editor] = control
                    if editor in linked_controls:
                        linked_controls[editor].append((row_key, kind, key))
                        for column in self.basic_controls[editor].recipe.inputs:
                            drivers.update(source for source in (
                                self.conditions[row_key].get(column.reference), details.get(column.reference),
                            ) if source is not None)
                    clauses = depends(self.standard.id, row_key, key, kind) if depends else ()
                    if clauses:
                        sources = {**details, **self.conditions[row_key], **inputs}
                        self.dependencies[row_key, kind, key] = [
                            (sources[name], operator, Decimal(threshold)) for name, operator, threshold in clauses
                        ]
                        drivers.update(editor for editor, _, _ in self.dependencies[row_key, kind, key])

        def refresh_visibility():
            for editor in linked_controls:
                self.basic_controls[editor].refresh()
            visible = set()
            for row_key, (_, _, switch, details) in self.editors.items():
                for kind, inputs in (("context", self.conditions[row_key]), ("detail", details)):
                    if kind == "context" or switch.isChecked():
                        visible.update(editor for key, editor in inputs.items() if self._uses_field(row_key, kind, key))
            for editor, form in field_rows.items():
                if editor in share_editors:
                    continue
                field_widget = getattr(editor, "feedback_widget", editor)
                form.setRowVisible(field_widget, editor in visible)
                if editor in separate_controls:
                    form.setRowVisible(separate_controls[editor], editor in visible)

        for editor in drivers:
            if isinstance(editor, WheelSafeComboBox):
                editor.currentIndexChanged.connect(refresh_visibility)
            else:
                editor.textChanged.connect(refresh_visibility)
        for _, _, switch, _ in self.editors.values():
            switch.toggled.connect(refresh_visibility)
        for selector, _ in self.detail_variants.values():
            self.extra_draft_editors.append(selector)
            selector.currentIndexChanged.connect(refresh_visibility)
        for component in shared_panels.values():
            self.extra_draft_editors.extend(editor for group in component.quantities.values() for editor in group.values())
            self.draft_modes.append(component.use_percent)
            component.use_percent.toggled.connect(refresh_visibility)
        refresh_visibility()
        layout.addStretch()
        self.scroll.setWidget(pane)
        # 切换产品会重建明细控件，键盘仍须先经过输入区再到页脚。
        last = self.scroll
        widget = pane.nextInFocusChain()
        while pane.isAncestorOf(widget):
            if widget.focusPolicy() & Qt.FocusPolicy.TabFocus:
                last = widget
            widget = widget.nextInFocusChain()
        for action in self.trial_actions:
            self.setTabOrder(last, action)
            last = action

    def refresh_batch_output(self, row_key, control, output):
        if rows := control.rows():
            if not output.isReadOnly():
                output.manual_output = output.text()
            output.setReadOnly(True)
            try:
                entry, _ = derive_entry(
                    self.standard.id, row_key, {"detail": {}, "basic_inputs": {"detail": {"composition": rows}}},
                    {"detail": {"composition": control.label}},
                )
                value = entry["detail"]["output"]
            except (ValueError, TypeError, DecimalException):
                value = ""
            output.setText(value)
            output.refresh_feedback()
        elif output.isReadOnly():
            output.setReadOnly(False)
            output.setText(output.manual_output)

    def _basic_field_active(self, row_key, kind, name):
        return (kind == "context" or self.editors[row_key][2].isChecked()) and self._uses_field(row_key, kind, name)

    def _basic_source_value(self, bindings, name):
        for row_key, kind, key in bindings:
            if not self._basic_field_active(row_key, kind, key):
                continue
            for group in reference_kinds(kind):
                inputs = self.conditions[row_key] if group == "context" else self.editors[row_key][3]
                if name in inputs and self._basic_field_active(row_key, group, name):
                    value = input_value(inputs[name])
                    if not is_blank(value):
                        return value
            return None
        return None

    def _uses_field(self, row_key, kind, key):
        if not share_uses_percent(self.share_inputs[row_key]):
            if kind == "detail" and key == "output":
                return False
            if kind == "context" and key in share_condition_keys(self.standard.id, row_key):
                return False
        if kind == "detail" and row_key in self.detail_variants:
            selector, variant_keys = self.detail_variants[row_key]
            if key in variant_keys and key not in (selector.currentData() or ()):
                return False
        return matches_conditions(self.dependencies.get((row_key, kind, key), ()))

    def run(self):
        if self.product.currentData() is None:
            self.error.setText("请先选择适用的产品和工艺")
            (self.search if self.product.count() == 0 and self.search is not None else self.product).setFocus()
            return
        organization = self.organization.text().strip()
        period = self.period.text().strip()
        if re.fullmatch(r"[0-9]{4}/[0-9]{2}", period):
            period = period.replace("/", "-")
        if not organization:
            self.error.setText("请填写企业名称。")
            self.organization.setFocus()
            return
        if date_range(period) is None:
            self.error.setText("请填写有效统计期，例如 2025年、2025-09 或 2025年第三季度。")
            self.period.setFocus()
            return
        entries = {}
        problems = {}
        for key, (actual, count, switch, detail) in self.editors.items():
            entry = {"detail": {k: input_value(e) if self._uses_field(key, "detail", k) else "" for k, e in detail.items()}} if switch.isChecked() else {"value": actual.text().strip()}
            if switch.isChecked() and key in self.detail_variants:
                selector, _ = self.detail_variants[key]
                if selector.currentData() is None:
                    problems[selector] = "请选择产量填报方式"
            active_editors = [editor for name, editor in self.conditions[key].items()
                              if self._uses_field(key, "context", name)]
            if switch.isChecked():
                active_editors.extend(editor for name, editor in detail.items() if self._uses_field(key, "detail", name))
            else:
                active_editors.append(actual)
            if count is not None:
                active_editors.append(count)
            if switch.isChecked() and key.startswith("ferrosilicon-"):
                batch = self.basic_controls.get(detail.get("composition"))
                if batch and batch.rows() and not input_value(detail["output"]):
                    active_editors.remove(detail["output"])
            for editor in active_editors:
                if isinstance(editor, DecimalField) and (message := editor.check_on_submit()):
                    problems[editor] = message
            if count is not None:
                entry["count"] = count.text().strip()
            entry["conditions"] = {k: input_value(e) if self._uses_field(key, "context", k) else ""
                                   for k, e in self.conditions[key].items()}
            if (shares := read_share_inputs(self.share_inputs[key], problems)) is not None:
                for name in share_condition_keys(self.standard.id, key):
                    entry["conditions"].pop(name, None)
                entry["share_quantities"] = shares
            for kind, inputs in (("context", self.conditions[key]), ("detail", detail if switch.isChecked() else {})):
                for name, editor in inputs.items():
                    control = self.basic_controls.get(editor)
                    if control is not None and self._uses_field(key, kind, name):
                        if (raw_rows := control.rows()) is not None:
                            entry.setdefault("basic_inputs", {}).setdefault(kind, {})[name] = raw_rows
                            if message := control.check_on_submit():
                                problems[editor] = message
            if switch.isChecked():
                for name, (source, scale) in self.derived_inputs[key].items():
                    sources = (source,) if isinstance(source, str) else source
                    try:
                        with localcontext(PROFILE.decimal_context()):
                            amounts = [parse_decimal(entry["conditions"][k],
                                                     field_name=self.conditions[key][k].accessibleName()) for k in sources]
                            total = sum(amounts[1:], amounts[0])
                            raw = str(scale_detail_quantity(total, scale))
                    except (ValueError, DecimalException):
                        # 上游条件已在原控件提示；继续独立核算同组其余有效指标。
                        raw = ""
                    entry["detail"][name] = raw
            entries[key] = entry
        try:
            result = assess(self.standard, self.product.currentData(), entries,
                            organization=organization, period=period)
        except (ValueError, TypeError, DecimalException) as exc:
            if not problems:
                self.error.setText(str(exc))
                return
            first = next(iter(problems))
            remaining = len(problems) - 1
            followup = f"另有 {remaining} 处待完善。" if remaining else ""
            self.error.setText(f"请检查{first.accessibleName()}。{followup}" if isinstance(first, DecimalField)
                               else f"{problems[first]}。{followup}")
            self.scroll.ensureWidgetVisible(first)
            first.setFocus()
            return
        self.error.clear()
        dialog = ResultDialog(result, self.writer, self, new_result=True)
        dialog.exec()
        if dialog.saved:
            self.saved_form = self.form_data()
            if dialog.batch_saved:
                self.accept()


class ResultDialog(QDialog):
    def __init__(self, record, writer, parent=None, *, new_result=False):
        super().__init__(parent)
        self.record, self.writer = record, writer
        self.saved = False
        self.batch_saved = False
        self.batch_owner = parent if new_result and hasattr(parent, "finish_batch") else None
        self.setWindowTitle("指标试算结果")
        self.resize(780, 620)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName("试算结果与依据")
        body = QWidget()
        content = QVBoxLayout(body)
        content.setContentsMargins(16, 12, 16, 16)
        content.setSpacing(9)
        title = note(record.standard_number + " " + record.title)
        title.setProperty("class", "sectionTitle")
        content.addWidget(title)
        host = self.parentWidget()
        while host is not None and not hasattr(host, "open_official_source"):
            host = host.parentWidget()
        if host is not None:
            source = QPushButton("查看标准原文")
            source.setAutoDefault(False)
            source.clicked.connect(lambda: host.open_official_source(record.standard_id))
            content.addWidget(source)
        content.addWidget(note(TRIAL_USE_NOTE))
        reminder = phosphate_note(record.standard_id, (item.label for item in record.results))
        if reminder:
            content.addWidget(note(reminder))
        content.addWidget(note(record.rule_source_note))
        if record.organization or record.period:
            content.addWidget(note("　".join(filter(None, (record.organization, record.period)))))
        if record.edition_note:
            content.addWidget(note(record.edition_note))
        if record.period_note:
            content.addWidget(note(record.period_note))
        content.addWidget(note(result_summary(record.results)))
        shown_batches = set()
        for item in record.results:
            heading = item.label if item.label.endswith(item.metric) else f"{item.label} · {item.metric}"
            reading = item.grade if item.grade == "暂不能判定" else f"{compact_actual(item)} {display_unit(item.unit)}　{item.grade}"
            result = note(f"{heading}\n{reading}")
            result.setProperty("resultTone", result_tone(item.grade))
            content.addWidget(result)
            if new_result and item.grade != "暂不能判定":
                if record.standard_id == CEMENT_STANDARD_ID:
                    guidance = CEMENT_CHECK
                elif item.input_mode == "detail":
                    guidance = "核对明细计量单位和统计范围；按产量折算时确认分母是同一统计期的规定产量。"
                else:
                    guidance = direct_input_hint(item.unit) + "请核对产品、工艺和统计边界。"
                check = quantity_check(item.actual, item.limits, item.unit, guidance)
                if not check and item.actual is not None and "修约前数值" in item.inputs:
                    before = item.inputs["修约前数值"]
                    check = quantity_check(before, item.limits, item.unit, guidance)
                    if check:
                        check = check.replace("本项结果", "本项修约前数值", 1)
                if not check and record.standard_id in STANDARDS and Decimal(item.inputs.get("修约前数值", item.actual)).is_zero():
                    warning = getattr(adapter_for(record.standard_id), "zero_result_warning", None)
                    if warning:
                        check = warning(record.standard_id, item.row_key)
                if check:
                    warning = note(check)
                    warning.setProperty("class", "dataCheck")
                    content.addWidget(warning)
            limits = item.limits_text()
            if limits:
                content.addWidget(note(f"{limits}（{display_unit(item.unit)}）"))
            if gap := threshold_gap(item):
                content.addWidget(note(gap))
            batches = silicon_batches(record, item)
            if batches and batches not in shown_batches:
                shown_batches.add(batches)
                content.addWidget(note("硅铁分批数据"))
                content.addWidget(silicon_batch_table(batches))
            basis = note(f"{item.reference}　{item.basis}")
            disclosure = QCheckBox("查看统计口径与依据")
            disclosure.setAccessibleName(f"查看统计口径与依据：{item.metric}")
            basis.hide()
            disclosure.toggled.connect(basis.setVisible)
            content.addWidget(disclosure)
            content.addWidget(basis)
            if item.inputs or item.grade != "暂不能判定":
                fields = {key: value for key, value in item.inputs.items()
                          if not (batches and key.startswith("合格产品Si实际成分") and key.endswith(" · 基础量"))}
                if item.grade != "暂不能判定":
                    fields = {"判定用值": f"{item.actual_text} {item.unit}", **fields}
                details = note("\n".join(f"{k}：{v}".replace("；第 ", "\n第 ") for k, v in fields.items()))
                if record.format_version != "uebench.industry.1" and item.grade != "暂不能判定":
                    toggle = QCheckBox("查看完整数值与计算输入")
                    toggle.setAccessibleName(f"查看计算输入：{item.label} · {item.metric}")
                    content.addWidget(toggle)
                    details.hide()
                    toggle.toggled.connect(details.setVisible)
                content.addWidget(details)
        trace = QCheckBox("查看标准原文摘要与版本信息")
        versions = note(f"标准原文 SHA-256：{record.source_sha256}\n"
                        f"试算规则版本：{record.rule_revision}　计算器版本：{record.calculator_version}")
        versions.hide()
        trace.toggled.connect(versions.setVisible)
        content.addWidget(trace)
        content.addWidget(versions)
        content.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll)
        layout.addWidget(note("保存并归集后可在「对标记录 → 企业对标台账」查看。换机请选择「设置 → 备份全部业务数据」，未归集的试算 JSON 请另行复制。"))
        actions = QHBoxLayout()
        actions.addStretch()
        self.include_trace = QCheckBox("附计算明细与软件追溯")
        self.include_trace.setToolTip("附基础数据、计算说明、完整判定值和软件与规则版本，便于复核。")
        actions.addWidget(self.include_trace)
        export = QPushButton("导出报告（Word）")
        export.clicked.connect(self.export)
        actions.addWidget(export)
        save = QPushButton("保存试算并返回工作台" if self.batch_owner else "保存试算记录")
        save.setProperty("role", "primary")
        save.setDefault(True)
        save.clicked.connect(self.save)
        actions.addWidget(save)
        layout.addLayout(actions)

    def save(self):
        if self.batch_owner is not None:
            try:
                data = self.record.saved_json().encode("utf-8")
                saved_path = self.batch_owner.batch_archive.archive(data)
                key = sha256(saved_path.read_bytes()).hexdigest()
                self.batch_owner.finish_batch(key, self.record)
            except (ValueError, OSError, RuntimeError) as exc:
                QMessageBox.warning(self, "批次试算保存未完成", str(exc))
                return
            self.saved = self.batch_saved = True
            self.accept()
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存试算记录", record_filename(self.record, "json"), "试算记录 (*.json)")
        if path:
            try:
                data = self.record.saved_json().encode("utf-8")
            except ValueError as exc:
                QMessageBox.warning(self, "保存失败", str(exc))
                return
            output = QSaveFile(path)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
                QMessageBox.warning(self, "保存失败", output.errorString())
                return
            self.saved = True
            owner = self.parentWidget()
            while owner is not None and not hasattr(owner, "context"):
                owner = owner.parentWidget()
            if owner is not None:
                try:
                    owner.context.trial_archive.archive(data)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, "试算文件已保存", f"台账归集失败，可在企业对标台账中重新归集。\n{trial_read_error(exc)}")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出试算结果", record_filename(self.record, "docx"), "Word (*.docx)")
        if path:
            try:
                self.writer.write_industry(self.record, Path(path), include_trace=self.include_trace.isChecked())
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "导出失败", str(exc))
