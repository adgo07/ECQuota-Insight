"""跨标准批次工作台，办理与历史导出由宿主窗口连接到既有页面。"""
from __future__ import annotations

import csv
from pathlib import Path
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from openpyxl.utils.exceptions import InvalidFileException
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QTabBar, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from uebench.application.batch_inputs import column_guide
from uebench.application.evaluation_support import supports_formal_evaluation
from .standard_ui import standard_adapter
from .wheel_safe_combo import WheelSafeComboBox


_IMPORT_HINT = "支持从 WPS 粘贴或导入企业名称、标准编号或产品、年度和期间。文件可预填指定业务列，其他数据在评价页补录。"


class BatchWorkbench(QDialog):
    start_requested = Signal(str)
    ledger_requested = Signal()
    result_requested = Signal(str)

    def __init__(self, store, standards, parent=None):
        super().__init__(parent)
        self.store = store
        self.standards = list(standards)
        self.by_id = {s.id: s for s in self.standards}
        self.modes = {}
        for standard in self.standards:
            adapter = standard_adapter(standard.id)
            if adapter and adapter.editor and supports_formal_evaluation(standard.id):
                self.modes[standard.id] = "正式评价"
            elif adapter and adapter.trial_dialog:
                self.modes[standard.id] = "仅试算"
        self.setWindowTitle("批量对标工作台")
        screen = self.screen().availableGeometry()
        self.resize(min(1180, screen.width() - 32), min(720, screen.height() - 64))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)
        heading = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setProperty("class", "sectionTitle")
        heading.addWidget(self.title, 1)
        configure = QPushButton("批次设置")
        configure.clicked.connect(self.configure)
        self.clear_button = QPushButton("清空名单")
        self.clear_button.clicked.connect(self.clear)
        heading.addWidget(configure)
        heading.addWidget(self.clear_button)
        outer.addLayout(heading)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        self.progress.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.progress)
        actions = QHBoxLayout()
        self.import_button = QPushButton("导入名单（XLSX / CSV）")
        self.import_button.clicked.connect(self.choose_file)
        self.paste_button = QPushButton("粘贴名单")
        self.paste_button.clicked.connect(self.paste)
        self.feedback_button = QPushButton("查看导入明细")
        self.feedback_button.clicked.connect(self.show_feedback)
        self.feedback_button.hide()
        for button in (self.import_button, self.paste_button, self.feedback_button):
            actions.addWidget(button)
        columns = QPushButton("查看可导入列")
        columns.clicked.connect(lambda: self._show_import_text("可导入列（可复制）", column_guide()))
        actions.addWidget(columns)
        actions.addStretch()
        self.ledger_button = QPushButton("核对结果并导出")
        self.ledger_button.clicked.connect(self.ledger_requested.emit)
        actions.addWidget(self.ledger_button)
        outer.addLayout(actions)
        self.notice = QLabel(_IMPORT_HINT)
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.notice)
        self.status_tabs = QTabBar()
        self.status_tabs.setAccessibleName("任务状态筛选")
        self.status_tabs.setExpanding(False)
        for label in ("全部", "待办", "缺项", "已完成"):
            self.status_tabs.addTab(label)
        self.status_tabs.setTabToolTip(1, "未开始、进行中和缺项的任务")
        filters = QHBoxLayout()
        filters.addWidget(self.status_tabs)
        filters.addStretch()
        self.mode_summary = QLabel()
        filters.addWidget(self.mode_summary)
        self.standard_filter = WheelSafeComboBox()
        self.standard_filter.setAccessibleName("按标准评价方式筛选")
        self.standard_filter.addItems(["全部标准", "正式评价", "仅试算", "待确认"])
        filters.addWidget(self.standard_filter)
        outer.addLayout(filters)
        self.table = QTableWidget(0, 6)
        self.table.setAccessibleName("批次企业任务")
        self.table.setHorizontalHeaderLabels(["企业名称", "适用标准 / 产品", "统计期", "办理状态", "已保存结果 / 待补资料", "操作"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(False)
        for column in (0, 1, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 116)
        self.table.setColumnWidth(3, 82)
        self.table.setColumnWidth(5, 84)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setMinimumSectionSize(46)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda item: self.start_row(self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)))
        outer.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.correct_standard = QPushButton("选择适用标准")
        self.correct_standard.clicked.connect(self.change_standard)
        self.mark_missing = QPushButton("标记缺项")
        self.mark_missing.clicked.connect(self.flag_missing)
        footer.addWidget(self.correct_standard)
        footer.addWidget(self.mark_missing)
        footer.addStretch()
        self.next_button = QPushButton("办理下一项")
        self.next_button.setProperty("role", "primary")
        self.next_button.clicked.connect(self.start_next)
        footer.addWidget(self.next_button)
        outer.addLayout(footer)
        self.status_tabs.currentChanged.connect(lambda _: self.refresh())
        self.standard_filter.currentIndexChanged.connect(lambda _: self.refresh())
        self._feedback = None
        self.refresh()

    def selected_id(self):
        index = self.table.currentRow()
        item = self.table.item(index, 0) if index >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selection_changed(self):
        task_id = self.selected_id()
        rows = self.store.rows
        selected = next((r for r in rows if r.id == task_id), None)
        editable = bool(selected and selected.state != "已完成")
        self.correct_standard.setEnabled(editable)
        self.mark_missing.setEnabled(editable)
        if rows and all(row.state == "已完成" for row in rows):
            self.next_button.setText(f"核对并导出全部 {len(rows)} 项")
            self.next_button.setEnabled(True)
        elif selected:
            action = "办理" if editable else "核对"
            name = self.next_button.fontMetrics().elidedText(selected.organization, Qt.TextElideMode.ElideRight, 165)
            self.next_button.setText(f"{action} · {name}")
            self.next_button.setToolTip(f"{action} · {selected.organization}")
            self.next_button.setEnabled(True)
        else:
            self.next_button.setText("请选择待办企业")
            self.next_button.setEnabled(False)

    def refresh(self, prefer_next_after=None):
        previous = self.selected_id()
        all_rows = self.store.rows
        labels = ("全部标准", "正式评价", "仅试算", "待确认")
        route_rows = [all_rows] + [[r for r in all_rows if self.modes.get(r.standard_id, "待确认") == label]
                                   for label in labels[1:]]
        route = self.standard_filter.currentIndex()
        self.standard_filter.blockSignals(True)
        for i, label in enumerate(labels):
            self.standard_filter.setItemText(i, f"{label} {len(route_rows[i])}")
        if prefer_next_after and all(r.state == "已完成" for r in route_rows[route]):
            route = 0
            self.standard_filter.setCurrentIndex(route)
        self.standard_filter.blockSignals(False)
        self.mode_summary.setText("　".join(f"{label} {len(rows)}" for label, rows in zip(labels[1:], route_rows[1:])))
        filtered = route_rows[route]
        groups = [filtered, [r for r in filtered if r.state != "已完成"],
                  [r for r in filtered if r.state == "缺项"], [r for r in filtered if r.state == "已完成"]]
        mode = self.status_tabs.currentIndex()
        self.status_tabs.blockSignals(True)
        for i, title in enumerate(("全部", "待办", "缺项", "已完成")):
            self.status_tabs.setTabText(i, f"{title} {len(groups[i])}")
        if prefer_next_after and not groups[mode]:
            mode = 1 if groups[1] else 3
            self.status_tabs.setCurrentIndex(mode)
        self.status_tabs.blockSignals(False)
        rows = groups[mode]
        self.title.setText(f"{self.store.name}　·　批量对标工作台")
        formal = sum(r.state == "已完成" and r.record_kind == "正式记录" for r in all_rows)
        trials = sum(r.state == "已完成" and r.record_kind == "试算记录" for r in all_rows)
        self.ledger_button.setText(f"核对并导出已办 {formal + trials} 项" if formal + trials else "核对结果并导出")
        self.ledger_button.setProperty("role", "primary" if formal + trials else "")
        self.ledger_button.style().unpolish(self.ledger_button)
        self.ledger_button.style().polish(self.ledger_button)
        states = [r.state for r in all_rows]
        self.progress.setText(f"名单 {len({r.organization for r in all_rows})} 家　·　默认统计期 {self.store.year}年 {self.store.period}　　 已完成 {formal + trials}/{len(all_rows)} 项"
                              f"（正式 {formal}，试算 {trials}）　·　未开始 {states.count('未开始')}　"
                              f"进行中 {states.count('进行中')}　缺项 {states.count('缺项')}")
        self.table.setRowCount(0)
        for i, task in enumerate(rows):
            self.table.insertRow(i)
            standard = self.by_id.get(task.standard_id)
            label = f"待确认 · {task.standard_hint}" if task.standard_hint else "待选择标准"
            if standard:
                mode = self.modes.get(standard.id, "待确认")
                label = f"{mode} ·{standard.number}"
            values = [task.organization, " ".join(filter(None, (label, task.product))),
                      f"{task.year}年 {task.period}", task.state,
                      (task.result or task.record_kind if task.state == "已完成" else task.reason or "—")]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, task.id)
                cell.setToolTip(f"{standard.number} {standard.title}" if col == 1 and standard else value)
                if col == 3:
                    cell.setForeground(QColor({"已完成": "#197459", "缺项": "#9B5C08",
                                               "进行中": "#176AA3", "未开始": "#53687A"}[task.state]))
                self.table.setItem(i, col, cell)
            button = QPushButton("核对" if task.state == "已完成" else "开始" if task.state == "未开始" else "继续")
            button.clicked.connect(lambda _checked=False, task_id=task.id: self.start_row(task_id))
            self.table.setCellWidget(i, 5, button)
        pending = [i for i, r in enumerate(rows) if r.state != "已完成"]
        index = next((i for i, r in enumerate(rows) if r.id == previous), pending[0] if pending else 0)
        if prefer_next_after and pending:
            positions = {r.id: i for i, r in enumerate(all_rows)}
            after = positions.get(prefer_next_after, -1)
            index = next((i for i in pending if positions[rows[i].id] > after), pending[0])
        if rows:
            self.table.selectRow(index)
            if prefer_next_after:
                self.table.scrollToItem(self.table.item(index, 0))
                self.table.setFocus()
        self.clear_button.setEnabled(bool(all_rows))
        self.ledger_button.setEnabled(bool(all_rows))
        self._selection_changed()

    def _save(self, action):
        try:
            value = action()
        except (OSError, ValueError, BadZipFile, InvalidFileException, csv.Error, ParseError, KeyError) as exc:
            QMessageBox.warning(self, "批次未能更新", str(exc))
            self.refresh()
            return None
        self.refresh()
        return value

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入企业名单", "", "企业名单 (*.xlsx *.csv)")
        if path:
            self._import(lambda: self.store.import_file(Path(path), self.standards))

    def paste(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("粘贴企业名单")
        dialog.resize(620, 350)
        layout = QVBoxLayout(dialog)
        tip = QLabel("一列名称可直接粘贴，每行一家。多列请连同表头粘贴。\n" + _IMPORT_HINT)
        tip.setWordWrap(True)
        layout.addWidget(tip)
        field = QPlainTextEdit()
        field.setAccessibleName("企业名单")
        field.setPlaceholderText("企业名称　主要产品　统计期")
        layout.addWidget(field)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("加入批次")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            self._import(lambda: self.store.import_text(field.toPlainText(), self.standards))

    def _import(self, action):
        result = self._save(action)
        if result is not None:
            self._feedback = result
            self.notice.setText(result.summary())
            self.feedback_button.setVisible(bool(result.details()))

    def show_feedback(self):
        if self._feedback:
            self._show_import_text("名单识别结果", self._feedback.summary() + "\n" + self._feedback.details())

    def _show_import_text(self, title, text):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(640, 460)
        layout = QVBoxLayout(dialog)
        content = QPlainTextEdit()
        content.setReadOnly(True)
        content.setPlainText(text)
        layout.addWidget(content)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def configure(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("批次设置")
        form = QFormLayout(dialog)
        name = QLineEdit(self.store.name)
        year = QLineEdit(self.store.year)
        period = QLineEdit(self.store.period)
        form.addRow("批次名称", name)
        form.addRow("默认统计年度", year)
        form.addRow("默认期间", period)
        form.addRow(QLabel("默认统计期用于后续导入时缺少相应列的任务。"))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            self._save(lambda: self.store.configure(name.text(), year.text(), period.text()))

    def clear(self):
        if QMessageBox.question(self, "清空批次名单", "清空当前批次和任务关联？已保存的评价和试算记录仍可在台账查看。",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._save(self.store.clear)
            self.notice.setText(_IMPORT_HINT)
            self.feedback_button.hide()

    def flag_missing(self):
        task_id = self.selected_id()
        if not task_id:
            return
        reason, ok = QInputDialog.getText(self, "标记缺项", "请填写待补的资料或字段")
        if ok and reason.strip():
            self._save(lambda: self.store.missing(task_id, reason.strip()))

    def _choose_standard(self, task):
        dialog = QDialog(self)
        dialog.setWindowTitle("选择适用标准")
        layout = QVBoxLayout(dialog)
        label = QLabel(f"{task.organization}　{task.product}")
        label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(label)
        combo = WheelSafeComboBox()
        combo.setAccessibleName("适用标准")
        combo.addItem("请选择适用标准")
        for s in self.standards:
            mode = self.modes.get(s.id)
            if not mode:
                continue
            combo.addItem(f"{s.number} {s.title} · {mode}", s.id)
        combo.setCurrentIndex(max(0, combo.findData(task.standard_id)))
        layout.addWidget(combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(bool(combo.currentData()))
        combo.currentIndexChanged.connect(lambda _: ok.setEnabled(bool(combo.currentData())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return combo.currentData() if dialog.exec() else None

    def change_standard(self):
        task_id = self.selected_id()
        if task_id:
            task = self.store.get(task_id)
            selected = self._choose_standard(task)
            if selected:
                self._save(lambda: self.store.choose_standard(task_id, selected))

    def start_row(self, task_id):
        task = self.store.get(task_id)
        if task.state == "已完成":
            self.result_requested.emit(task.id)
            return
        standard_id = task.standard_id if task.standard_id in self.modes else self._choose_standard(task)
        if standard_id and self._save(lambda: self.store.start(task.id, standard_id)):
            self.start_requested.emit(task.id)

    def start_next(self):
        rows = self.store.rows
        if rows and all(row.state == "已完成" for row in rows):
            self.ledger_requested.emit()
        elif self.selected_id():
            self.start_row(self.selected_id())
