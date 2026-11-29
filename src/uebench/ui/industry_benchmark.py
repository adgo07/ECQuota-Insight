"""产业标准按指标试算；快照可独立保存、查看及导出。"""
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, QStringListModel, Qt
from PySide6.QtWidgets import (
    QCheckBox, QCompleter, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from uebench.application.industry_benchmark import IndustrySnapshot, adapter_for, assess, edition_notice, context_fields, load_rules, product_groups
from uebench.domain.models import CEMENT_STANDARD_ID, parse_decimal
from uebench.domain.numeric import ECQUOTA_DECIMAL_FULL_VALUE_V1 as PROFILE
from .result_checks import CEMENT_CHECK, quantity_check
from .numeric_feedback import DecimalField
from .wheel_safe_combo import WheelSafeComboBox


def note(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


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


def input_field(form, label, choices):
    if not choices:
        return decimal_field(form, label)
    editor = WheelSafeComboBox()
    caption = label.split("（")[0]
    editor.setAccessibleName(caption)
    editor.setPlaceholderText("请选择")
    for value, title in choices:
        editor.addItem(title, value)
    editor.setCurrentIndex(-1)
    form.addRow(caption, editor)
    return editor


def input_value(editor):
    if isinstance(editor, WheelSafeComboBox):
        return editor.currentData() or ""
    return editor.text().strip()


class IndustryDialog(QDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard = standard
        self.writer = writer
        self.groups = product_groups(load_rules(standard)[0])
        self.setWindowTitle(f"{standard.number} · 指标试算")
        self.resize(740, 650)
        layout = QVBoxLayout(self)
        layout.addWidget(note(standard.title))
        if notice := edition_notice(standard):
            layout.addWidget(note(notice))
        form = QFormLayout()
        if len(self.groups) > 12:
            search = field(form, "筛选工艺")
            search.setPlaceholderText("输入产品、工序或规格关键词")
            self.search_model = QStringListModel(self)
            self.completer = QCompleter(self.search_model, self)
            self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self.completer.setWidget(search)
            self.completer.activated[str].connect(self.select_match)
            search.textEdited.connect(self.filter_groups)
        self.product = WheelSafeComboBox()
        for key, rows in self.groups.items():
            self.product.addItem(" / ".join(dict.fromkeys(r["label"] for r in rows)), key)
        if len(self.groups) > 1:
            self.product.setPlaceholderText("请选择产品及工艺档位")
            self.product.setCurrentIndex(-1)
        form.addRow("产品 / 工艺", self.product)
        self.organization = field(form, "评价对象（选填）")
        self.period = field(form, "统计期（选填）")
        layout.addLayout(form)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.error = note("")
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        history = QPushButton("打开已保存试算")
        history.clicked.connect(self.open_saved)
        buttons.addWidget(history)
        buttons.addStretch()
        run = QPushButton("计算并查看结果")
        run.clicked.connect(self.run)
        buttons.addWidget(run)
        layout.addLayout(buttons)
        self.product.currentIndexChanged.connect(self.build_fields)
        self.build_fields()

    def filter_groups(self, text):
        names = [self.product.itemText(i) for i in range(self.product.count())]
        matches = [name for name in names if all(t.casefold() in name.casefold() for t in text.split())]
        self.search_model.setStringList(matches)
        self.completer.complete()
        self.error.setText(f"匹配 {len(matches)} 项，请选择工艺" if text else "")

    def select_match(self, name):
        index = self.product.findText(name)
        if index >= 0:
            self.product.setCurrentIndex(index)

    def build_fields(self):
        pane = QWidget()
        layout = QVBoxLayout(pane)
        self.editors = {}
        self.error.clear()
        adapter = adapter_for(self.standard.id)
        group = self.product.currentData()
        shared_fields = getattr(adapter, "shared_fields", None)
        shared_keys = set(shared_fields(self.standard.id, group)) if shared_fields and group is not None else set()
        shared_form = QFormLayout()
        layout.addLayout(shared_form)
        shared_inputs = {}
        switches = []
        self.conditions = {}
        self.derived_inputs = {}
        condition_inputs = {}
        for row in self.groups.get(group, []):
            layout.addWidget(note(row["basis"] + "（" + row["reference"] + "）"))
            form = QFormLayout()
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
                    condition_inputs[key, label] = input_field(form, label, choices)
                self.conditions[row["key"]][key] = condition_inputs[key, label]
            bindings = getattr(adapter, "detail_from_conditions", None)
            self.derived_inputs[row["key"]] = bindings(self.standard.id, row["key"]) if bindings else {}
            details = adapter.fields(self.standard.id, row["key"])
            switch = QCheckBox("从明细计算" + row["metric"])
            detail_inputs = {}
            if details:
                form.addRow(switch)
                detail_form = QFormLayout()
                detail_panel = QWidget()
                detail_panel.setLayout(detail_form)
                layout.addWidget(detail_panel)
                option_provider = getattr(adapter, "detail_options", None)
                for key, label in details:
                    if key in self.derived_inputs[row["key"]]:
                        continue
                    choices = option_provider(self.standard.id, row["key"], key) if option_provider else []
                    if key in shared_keys:
                        if key not in shared_inputs:
                            shared_inputs[key] = input_field(shared_form, label, choices)
                        detail_inputs[key] = shared_inputs[key]
                    else:
                        detail_inputs[key] = input_field(detail_form, label, choices)
                switches.append(switch)
                detail_panel.hide()
                switch.toggled.connect(detail_panel.setVisible)
                switch.toggled.connect(lambda on, f=form, a=actual.feedback_widget: f.setRowVisible(a, not on))
            self.editors[row["key"]] = (actual, count, switch, detail_inputs)
        def show_common():
            for key, editor in shared_inputs.items():
                widget = editor.feedback_widget if isinstance(editor, DecimalField) else editor
                shared_form.setRowVisible(widget, any(s.isChecked() and key in d for _, _, s, d in self.editors.values()))
        for switch in switches:
            switch.toggled.connect(show_common)
        show_common()
        layout.addStretch()
        self.scroll.setWidget(pane)

    def run(self):
        if self.product.currentData() is None:
            self.error.setText("请先选择适用的产品和工艺")
            return
        entries = {}
        for key, (actual, count, switch, detail) in self.editors.items():
            entry = {"detail": {k: input_value(e) for k, e in detail.items()}} if switch.isChecked() else {"value": actual.text().strip()}
            if count is not None:
                entry["count"] = count.text().strip()
            entry["conditions"] = {k: input_value(e) for k, e in self.conditions[key].items()}
            if switch.isChecked():
                for name, (source, scale) in self.derived_inputs[key].items():
                    raw = entry["conditions"][source]
                    try:
                        with localcontext(PROFILE.decimal_context()):
                            raw = str(parse_decimal(raw, field_name="净供电量") * scale)
                    except (ValueError, DecimalException):
                        pass  # 留给计算层给出该指标的输入提示。
                    entry["detail"][name] = raw
            entries[key] = entry
        try:
            result = assess(self.standard, self.product.currentData(), entries,
                            organization=self.organization.text().strip(), period=self.period.text().strip())
        except (ValueError, TypeError, DecimalException) as exc:
            self.error.setText(str(exc))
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
        self.setWindowTitle("指标试算结果")
        self.resize(700, 480)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        content = QVBoxLayout(body)
        content.addWidget(note(record.standard_number + " " + record.title))
        if record.organization or record.period:
            content.addWidget(note("　".join(filter(None, (record.organization, record.period)))))
        if record.edition_note:
            content.addWidget(note(record.edition_note))
        if record.period_note:
            content.addWidget(note(record.period_note))
        for item in record.results:
            content.addWidget(note(f"{item.label} · {item.metric}\n{item.actual_text} {item.unit}　{item.grade}"))
            if new_result and item.grade != "暂不能判定":
                if record.standard_id == CEMENT_STANDARD_ID:
                    guidance = CEMENT_CHECK
                elif item.input_mode == "detail":
                    guidance = "核对明细计量单位和统计范围；按产量折算时确认分母是同一统计期的规定产量。"
                else:
                    guidance = f"核对所录单位指标是否已换算为 {item.unit}，并确认适用的产品、工艺和统计边界。"
                check = quantity_check(item.actual, item.limits, item.unit, guidance)
                if check:
                    content.addWidget(note(check))
            limits = item.limits_text()
            content.addWidget(note(f"{limits}（{item.unit}）\n{item.reference}　{item.basis}"))
            if item.inputs:
                details = note("　".join(f"{k}：{v}" for k, v in item.inputs.items()))
                if record.format_version != "uebench.industry.1" and item.grade != "暂不能判定":
                    toggle = QCheckBox("查看本项计算输入")
                    content.addWidget(toggle)
                    details.hide()
                    toggle.toggled.connect(details.setVisible)
                content.addWidget(details)
        content.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll)
        actions = QHBoxLayout()
        for title, handler in (("保存试算记录", self.save), ("导出 Word", self.export)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            actions.addWidget(button)
        layout.addLayout(actions)

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存试算记录", self.record.standard_number + " 试算.json", "试算记录 (*.json)")
        if path:
            output = QSaveFile(path)
            data = self.record.model_dump_json(indent=2).encode("utf-8")
            if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
                QMessageBox.warning(self, "保存失败", output.errorString())

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出试算结果", self.record.standard_number + " 试算.docx", "Word (*.docx)")
        if path:
            try:
                self.writer.write_industry(self.record, Path(path))
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "导出失败", str(exc))
