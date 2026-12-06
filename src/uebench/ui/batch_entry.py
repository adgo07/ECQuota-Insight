"""在批次任务中复用同一个正式标准编辑器和应用层保存入口。"""
from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from uebench.application.batch_inputs import FORM_COLUMNS
from uebench.application.gb29446 import GB29446_STANDARD_ID
from uebench.application.standard_modules import GB16780_STANDARD_ID, GB21342_STANDARD_ID
from uebench.domain.models import StandardSelectionMode


def _set_period(combo, custom, value):
    index = combo.findText(value)
    combo.setCurrentIndex(index if index >= 0 else combo.findText("自定义"))
    custom.setText("" if index >= 0 else value)
    combo.setEnabled(False)
    custom.setReadOnly(True)


def _prefill_form(editor, task):
    if task.standard_id == GB29446_STANDARD_ID:
        name, year = editor.gb29446_organization, editor.gb29446_year
        _set_period(editor.gb29446_period, editor.gb29446_custom_period, task.period)
        index = editor.gb29446_coal_type.findText(task.product)
        if index >= 0:
            editor.gb29446_coal_type.setCurrentIndex(index)
    elif task.standard_id == GB16780_STANDARD_ID:
        name, year = editor.form.organization, editor.form.year
        _set_period(editor.form.period, editor.form.custom_period, task.period)
    elif task.standard_id == GB21342_STANDARD_ID:
        name, year = editor.form.fields["object_name"], editor.form.fields["year"]
        editor.form.fields["period"].setText(task.period)
        editor.form.lock_period()
    else:
        raise ValueError("当前标准未配置正式批次录入表单。")
    name.setText(task.organization)
    year.setText(str(task.year))
    name.setReadOnly(True)
    year.setReadOnly(True)
    if task.standard_id == GB29446_STANDARD_ID:
        fields = {"electricity_consumption": editor.gb29446_electricity, "raw_coal_input": editor.gb29446_raw_coal}
    elif task.standard_id == GB16780_STANDARD_ID:
        fields = editor.form.lines[0].fields
    else:
        fields = editor.form.fields
    for column, key in FORM_COLUMNS[task.standard_id].items():
        if column in task.form_inputs:
            fields[key].setText(task.form_inputs[column])


def trial_period(task):
    if task.period == "全年":
        return f"{task.year}年"
    if task.period in ("上半年", "下半年") or task.period.endswith("季度"):
        return f"{task.year}年{task.period}"
    if task.period.endswith("月") and task.period[:-1].isdigit():
        return f"{task.year}-{int(task.period[:-1]):02d}"
    return task.period


class BatchFormalDialog(QDialog):
    def __init__(self, context, store, task, standard, editor_type, parent=None):
        super().__init__(parent)
        self.context, self.store, self.task, self.standard = context, store, task, standard
        self.record_key = None
        self.edited = False
        self.completed = False
        self.continue_after_save = False
        self.setWindowTitle(f"{task.organization} · 正式评价")
        region = self.screen().availableGeometry()
        self.resize(min(1040, region.width() - 40), min(780, region.height() - 64))
        layout = QVBoxLayout(self)
        heading = QLabel(f"{task.organization}　·　{task.year}年 {task.period}")
        heading.setProperty("class", "sectionTitle")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(QLabel(f"{standard.number}　{standard.title}"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        layout.addWidget(scroll, 1)
        content = QWidget()
        body = QVBoxLayout(content)
        self.editor = editor_type()
        self.editor.scroll = scroll
        body.addWidget(self.editor.form)
        if self.editor.result_section is not None:
            body.addWidget(self.editor.result_section)
        body.addStretch()
        scroll.setWidget(content)
        self.editor.activate(standard)
        _prefill_form(self.editor, task)
        if task.standard_id == GB29446_STANDARD_ID:
            from .coal_desktop import coal_requirements
            requirements = coal_requirements(standard)
            self.limits = QLabel()
            self.limits.setTextFormat(Qt.TextFormat.PlainText)
            self.limits.setWordWrap(True)
            self.limits.setProperty("class", "sectionTitle")
            layout.insertWidget(2, self.limits)
            def update_limits():
                product = self.editor.gb29446_coal_type.currentText()
                row = next((r for r in requirements.rows if r[0] == product), None)
                self.limits.setText(
                    f"{product}限额　1级 ≤ {row[3]}　｜　2级 ≤ {row[4]}　｜　3级 ≤ {row[5]} {row[2]}"
                    if row else "请选择选煤企业类型，核对对应的三级限额。"
                )
            self.editor.gb29446_coal_type.currentIndexChanged.connect(update_limits)
            update_limits()
            scope_note = QLabel("同一统计期取数：电量从原煤入厂输送至选煤产品出厂，含相关线损、电损；原煤量取实际入选吨数。")
            scope_note.setWordWrap(True)
            form_layout = self.editor.gb29446_form_container.layout()
            field_row, _ = form_layout.getWidgetPosition(self.editor.gb29446_business_fields)
            form_layout.insertRow(field_row, scope_note)
        self.editor.view_record.hide()
        self.editor.export_word.hide()
        self.editor.form.changed.connect(self._changed)
        self.editor.check_ready(standard)
        controls = QHBoxLayout()
        self.status = QLabel(f"本次保存至 {task.organization}。完成后可在工作台核对限值和判级依据。")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        controls.addWidget(self.status, 1)
        self.submit = QPushButton("计算并保存，返回工作台")
        self.submit.setProperty("role", "primary")
        self.submit.clicked.connect(self.save)
        self.next_submit = QPushButton("保存并办理下一家")
        self.next_submit.setVisible(any(row.id != task.id and row.state != "已完成" for row in store.rows))
        self.next_submit.clicked.connect(lambda: self.save(continue_after=True))
        controls.addWidget(self.next_submit)
        controls.addWidget(self.submit)
        layout.addLayout(controls)

    def _changed(self):
        self.edited = True
        self.editor.invalidate()

    def reject(self):
        if self.record_key and not self.completed:
            self.status.setText("正式记录已经保存。请点击“关联已保存记录并返回”，完成本批次登记。")
            return
        if self.edited and not self.record_key and QMessageBox.question(
            self, "返回工作台", "当前企业的录入尚未保存。放弃这次录入并返回工作台？",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Discard:
            return
        super().reject()

    def save(self, _checked=False, *, continue_after=False):
        self.submit.setEnabled(False)
        self.next_submit.setEnabled(False)
        try:
            if self.record_key is None:
                target = self.editor.calculate(self.context.application, self.standard,
                                               StandardSelectionMode.CURRENT, None)
                if target is not None:
                    self.editor.scroll.ensureWidgetVisible(target)
                if self.editor.saved_id is None:
                    notice = getattr(self.editor, "notice", None)
                    reason = (notice.text() if notice else "请检查并补齐表单中标记的资料。")
                    self.store.missing(self.task.id, reason)
                    self.status.setText("尚未保存正式记录，请核对表单提示。")
                    return
                self.record_key = self.editor.saved_id
                self.editor.form.setEnabled(False)
                self.submit.setText("关联已保存记录并返回")
            summary = next(item for item in self.context.application.list_ledger_evaluations()
                           if item.evaluation_id == self.record_key)
            result_text = f"{summary.status} · {summary.core_result}"
            if self.task.standard_id == GB29446_STANDARD_ID:
                view = self.context.application.get_report_view(self.record_key)
                thresholds = " / ".join(field.value for field in view.thresholds)
                if thresholds:
                    result_text += f"\n1/2/3级上限 {thresholds} {view.actual.unit}"
            self.store.complete(self.task.id, "正式记录", self.record_key, result_text)
            self.continue_after_save = continue_after
            self.completed = True
            self.accept()
        except (ValueError, OSError, RuntimeError, LookupError, StopIteration) as exc:
            message = "记录已保存，批次关联未完成。请重试。" if self.record_key else "此次办理未完成。"
            self.status.setText(message)
            QMessageBox.warning(self, "批次办理", f"{message}\n{exc}")
        finally:
            self.submit.setEnabled(True)
            self.next_submit.setEnabled(True)


def setup_trial(dialog, store, task, archive):
    """只绑定本次新计算、已归集的结果，回读旧快照不触发。"""
    dialog.organization.setText(task.organization)
    dialog.organization.setReadOnly(True)
    dialog.period.setText(trial_period(task))
    from uebench.domain.nx15.reporting_period import date_range
    if date_range(dialog.period.text()) is None:
        reason = "试算需要可识别的统计期间，请按年度、季度、月份或完整起止日期重新导入本项。"
        store.missing(task.id, reason)
        raise ValueError(reason)
    dialog.period.setReadOnly(True)
    index = dialog.product.findText(task.product)
    if index >= 0:
        dialog.product.setCurrentIndex(index)
    dialog.saved_form = dialog.form_data()
    dialog.batch_archive = archive

    def finish(record_key, result):
        counts = Counter(item.grade for item in result.results)
        summary = " / ".join(f"{grade} {count} 项" for grade, count in counts.items())
        store.complete(task.id, "试算记录", record_key, summary)

    dialog.finish_batch = finish
