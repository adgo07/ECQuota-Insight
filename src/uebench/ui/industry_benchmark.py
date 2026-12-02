"""产业标准按指标试算；快照可独立保存、查看及导出。"""
from decimal import Decimal, DecimalException, localcontext
from functools import partial
import re
from pathlib import Path

from PySide6.QtCore import QEvent, QIODevice, QSaveFile, QStringListModel, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QCompleter, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QButtonGroup, QRadioButton, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from uebench.application.industry_benchmark import STANDARDS, IndustrySnapshot, adapter_for, assess, edition_notice, context_fields, load_rules, product_groups
from uebench.domain.models import CEMENT_STANDARD_ID, parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE
from uebench.application.benchmark_display import result_tone, threshold_gap
from uebench.domain.basic_parameters import is_blank
from uebench.domain.trial_basic_inputs import basic_recipe, reference_kinds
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
    actions = QHBoxLayout()
    history = QPushButton("打开已保存试算")
    history.clicked.connect(open_saved)
    actions.addWidget(history)
    actions.addStretch()
    calculate = QPushButton("计算并查看结果")
    calculate.setProperty("role", "primary")
    calculate.setDefault(True)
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
    form.addRow(label, editor)
    return editor


def decimal_field(form, label, **rules):
    editor = DecimalField(label, **rules)
    caption = QLabel(label)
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


class IndustryDialog(QDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard = standard
        self.writer = writer
        self.groups = product_groups(load_rules(standard)[0])
        self.setWindowTitle(f"{standard.number} · 指标试算（测试）")
        self.resize(740, 650)
        layout = QVBoxLayout(self)
        title = note(standard.title)
        title.setProperty("class", "sectionTitle")
        layout.addWidget(title)
        if notice := edition_notice(standard):
            layout.addWidget(note(notice))
        form = _input_form()
        self.search_status = note("")
        self.search_status.hide()
        if len(self.groups) > 6:
            search = field(form, "筛选工艺")
            search.setPlaceholderText("输入产品、工序或规格关键词")
            self.search_model = QStringListModel(self)
            self.completer = QCompleter(self.search_model, self)
            self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self.completer.setWidget(search)
            self.completer.activated[str].connect(self.select_match)
            search.textEdited.connect(self.filter_groups)
            form.addRow(self.search_status)
        self.product = WheelSafeComboBox()
        self.product.setAccessibleName("产品 / 工艺")
        for key, rows in self.groups.items():
            self.product.addItem(" / ".join(dict.fromkeys(r["label"] for r in rows)), key)
        if len(self.groups) > 1:
            self.product.setPlaceholderText("请选择产品及工艺档位")
            self.product.setCurrentIndex(-1)
        form.addRow("产品 / 工艺", choice_widget(self.product))
        self.copy_materials = QPushButton("复制企业资料清单")
        self.copy_materials.clicked.connect(self.copy_material_list)
        form.addRow("", self.copy_materials)
        self.organization = field(form, "评价对象（选填）")
        self.period = field(form, "统计期（选填）")
        layout.addLayout(form)
        self.scroll = QScrollArea()
        self.scroll.setAccessibleName("试算输入")
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.error = note("")
        layout.addWidget(self.error)
        self.trial_actions = add_calculation_actions(layout, self.run, self.open_saved)
        self.product.currentIndexChanged.connect(self.build_fields)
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

    def filter_groups(self, text):
        names = [self.product.itemText(i) for i in range(self.product.count())]
        matches = [name for name in names if all(t.casefold() in name.casefold() for t in text.split())]
        self.search_model.setStringList(matches)
        self.completer.complete()
        message = f"匹配 {len(matches)} 项，请选择工艺" if matches else "未找到匹配的工艺"
        self.search_status.setText(message if text else "")
        self.search_status.setVisible(bool(text))

    def select_match(self, name):
        index = self.product.findText(name)
        if index >= 0:
            self.product.setCurrentIndex(index)
            self.search_status.hide()

    def build_fields(self):
        pane = QWidget()
        layout = QVBoxLayout(pane)
        self.editors = {}
        self.error.clear()
        adapter = adapter_for(self.standard.id)
        group = self.product.currentData()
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
            layout.addWidget(note(row["basis"] + "（" + row["reference"] + "）"))
            form = _input_form()
            layout.addLayout(form)
            minimum = None if row.get("allow_negative") else Decimal(row.get("minimum_actual", "0"))
            actual = decimal_field(form, f"{row['metric']}（{row['unit']}）", minimum=minimum, required=True)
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
                                details["output"].setPlaceholderText("按批折算时可留空，系统汇总各批产量")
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
            selector.currentIndexChanged.connect(refresh_visibility)
        for component in shared_panels.values():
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
            self.product.setFocus()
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
                            raw = str(total if scale == 1 else total * scale)
                    except (ValueError, DecimalException):
                        # 上游条件已在原控件提示；继续独立核算同组其余有效指标。
                        raw = ""
                    entry["detail"][name] = raw
            entries[key] = entry
        try:
            result = assess(self.standard, self.product.currentData(), entries,
                            organization=self.organization.text().strip(), period=self.period.text().strip())
        except (ValueError, TypeError, DecimalException) as exc:
            messages = list(dict.fromkeys([*problems.values(), str(exc)]))
            self.error.setText("；".join(messages))
            if problems:
                first = next(iter(problems))
                self.scroll.ensureWidgetVisible(first)
                first.setFocus()
            return
        self.error.clear()
        ResultDialog(result, self.writer, self, new_result=True).exec()

    def open_saved(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开试算记录", "", "试算记录 (*.json)")
        if path:
            try:
                record = IndustrySnapshot.model_validate_json(Path(path).read_bytes())
                record.require_product_scope()
                ResultDialog(record, self.writer, self).exec()
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "无法读取试算记录", str(exc))


class ResultDialog(QDialog):
    def __init__(self, record, writer, parent=None, *, new_result=False):
        super().__init__(parent)
        self.record, self.writer = record, writer
        self.setWindowTitle("试算结果（测试）")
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
        if record.organization or record.period:
            content.addWidget(note("　".join(filter(None, (record.organization, record.period)))))
        if record.edition_note:
            content.addWidget(note(record.edition_note))
        if record.period_note:
            content.addWidget(note(record.period_note))
        for item in record.results:
            heading = item.label if item.label.endswith(item.metric) else f"{item.label} · {item.metric}"
            reading = item.grade if item.grade == "暂不能判定" else f"{item.actual_text} {item.unit}　{item.grade}"
            result = note(f"{heading}\n{reading}")
            result.setProperty("resultTone", result_tone(item.grade))
            content.addWidget(result)
            if new_result and item.grade != "暂不能判定":
                if record.standard_id == CEMENT_STANDARD_ID:
                    guidance = CEMENT_CHECK
                elif item.input_mode == "detail":
                    guidance = "核对明细计量单位和统计范围；按产量折算时确认分母是同一统计期的规定产量。"
                else:
                    guidance = f"核对所录单位指标是否已换算为 {item.unit}，并确认适用的产品、工艺和统计边界。"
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
                content.addWidget(note(f"{limits}（{item.unit}）"))
            if gap := threshold_gap(item):
                content.addWidget(note(gap))
            basis = note(f"{item.reference}　{item.basis}")
            disclosure = QCheckBox("查看统计口径与依据")
            disclosure.setAccessibleName(f"查看统计口径与依据：{item.metric}")
            basis.hide()
            disclosure.toggled.connect(basis.setVisible)
            content.addWidget(disclosure)
            content.addWidget(basis)
            if item.inputs:
                details = note("　".join(f"{k}：{v}" for k, v in item.inputs.items()))
                if record.format_version != "uebench.industry.1" and item.grade != "暂不能判定":
                    toggle = QCheckBox("查看本项计算输入")
                    toggle.setAccessibleName(f"查看计算输入：{item.label} · {item.metric}")
                    content.addWidget(toggle)
                    details.hide()
                    toggle.toggled.connect(details.setVisible)
                content.addWidget(details)
        content.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll)
        layout.addWidget(note("试算记录单独保存为 JSON，换机时随项目资料复制。"))
        actions = QHBoxLayout()
        actions.addStretch()
        self.include_trace = QCheckBox("附软件追溯信息")
        self.include_trace.setChecked(record.standard_id == CEMENT_STANDARD_ID)
        actions.addWidget(self.include_trace)
        export = QPushButton("导出 Word")
        export.clicked.connect(self.export)
        actions.addWidget(export)
        save = QPushButton("保存试算记录")
        save.setProperty("role", "primary")
        save.setDefault(True)
        save.clicked.connect(self.save)
        actions.addWidget(save)
        layout.addLayout(actions)

    def save(self):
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

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出试算结果", record_filename(self.record, "docx"), "Word (*.docx)")
        if path:
            try:
                self.writer.write_industry(self.record, Path(path), include_trace=self.include_trace.isChecked())
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "导出失败", str(exc))
