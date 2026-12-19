from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, QSortFilterProxyModel, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from uebench.application.management_records import COLUMNS, formal_ledger_rows, read_trial, trial_read_error
from uebench.application.ledger_query import LedgerEntry, LedgerQuery, UNKNOWN_YEAR
from uebench.application.batch_export import batch_coverage, batch_ledger_rows
from .presentation import format_local_datetime
from .industry_benchmark import ResultDialog
from .wheel_safe_combo import WheelSafeComboBox


class LedgerTableModel(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.display_rows = []
        self.entries = []

    def replace_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.display_rows = [row.columns() for row in rows]
        self.entries = [LedgerEntry.index(row) for row in rows]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.ForegroundRole and not self.rows[index.row()].key:
            return QColor("#586D7C")
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            value = self.display_rows[index.row()][index.column()]
            if role == Qt.ItemDataRole.DisplayRole:
                row = self.rows[index.row()]
                if index.column() == 4 and row.kind == "试算记录":
                    return f"仅供试算 · {value}"
                if index.column() == 5:
                    try:
                        return format_local_datetime(datetime.fromisoformat(value))
                    except ValueError:
                        pass
            return value
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return super().headerData(section, orientation, role)


class LedgerFilter(QSortFilterProxyModel):
    def __init__(self, model, parent):
        super().__init__(parent)
        self.criteria = LedgerQuery()
        self.setSourceModel(model)

    def set_filters(self, query, kind, year):
        self.beginFilterChange()
        self.criteria = LedgerQuery(query=query, kind=kind, year=year)
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, source_row, _parent):
        return self.sourceModel().entries[source_row].matches(self.criteria)


class ManagementRecordsDialog(QDialog):
    batch_result_requested = Signal(str)

    def __init__(self, context, parent, *, roster=None):
        super().__init__(parent)
        self.context = context
        self.roster = roster
        self.return_to_batch = False
        self.archive = context.trial_archive
        self.formal_rows = formal_ledger_rows(context.application.list_ledger_evaluations())
        self.setWindowTitle("企业汇总台账")
        self.resize(min(1200, self.screen().availableGeometry().width() - 32), min(700, self.screen().availableGeometry().height() - 64))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        heading = QLabel("企业汇总台账")
        heading.setProperty("class", "sectionTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(heading, 1)
        self.scope = WheelSafeComboBox()
        self.scope.setAccessibleName("台账范围")
        if roster is not None and roster.rows:
            self.scope.addItem("本批次任务", "batch")
        self.scope.addItem("全部历史记录", "history")
        self.scope.setVisible(self.scope.count() > 1)
        title_row.addWidget(self.scope)
        layout.addLayout(title_row)
        self.count = QLabel()
        self.count.setTextFormat(Qt.TextFormat.PlainText)
        self.count.setWordWrap(True)
        layout.addWidget(self.count)
        self.search = QLineEdit()
        self.search.setPlaceholderText("按企业、标准或结果筛选")
        self.search.setAccessibleName("按企业、标准或结果筛选")
        self.search.setClearButtonEnabled(True)
        self.clear_filters = QPushButton("清除筛选")
        self.clear_filters.setAutoDefault(False)
        self.clear_filters.clicked.connect(self.reset_filters)
        self.kind = WheelSafeComboBox()
        self.kind.setAccessibleName("记录类型")
        self.kind.addItems(["所有记录", "正式记录", "试算记录"])
        self.year = WheelSafeComboBox()
        self.year.setAccessibleName("统计年度")
        year_label = QLabel("统计年度")
        year_label.setBuddy(self.year)
        controls = QHBoxLayout()
        controls.addWidget(self.search, 1)
        controls.addWidget(year_label)
        controls.addWidget(self.year)
        controls.addWidget(self.kind)
        controls.addWidget(self.clear_filters)
        layout.addLayout(controls)
        self.table = QTableView()
        self.table.setAccessibleName("企业汇总明细")
        self.table_model = LedgerTableModel(self)
        self.filtered_model = LedgerFilter(self.table_model, self)
        self.table.setModel(self.filtered_model)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        for column, width in enumerate((86, 180, 125, 225, 210, 142)):
            self.table.setColumnWidth(column, width)
        for column in (1, 3, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setMinimumSectionSize(44)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        add = QPushButton("归集试算文件")
        add.clicked.connect(self.import_trials)
        self.view_button = QPushButton("查看记录")
        self.view_button.setEnabled(False)
        self.view_button.clicked.connect(self.open_selected)
        self.table.doubleClicked.connect(lambda *_: self.open_selected())
        enter = QShortcut(QKeySequence(Qt.Key.Key_Return), self.table)
        enter.setContext(Qt.ShortcutContext.WidgetShortcut)
        enter.activated.connect(self.open_selected)
        self.table.selectionModel().selectionChanged.connect(self._update_view_button)
        self.export_button = QPushButton("导出当前汇总及 Word 报告")
        self.export_button.setToolTip("批量归档的试算报告包含保存时的软件追溯信息。")
        self.export_button.clicked.connect(self.export)
        self.export_button.setProperty("role", "primary")
        for button in (add, self.view_button, self.export_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter)
        self.kind.currentIndexChanged.connect(self.filter)
        self.year.currentIndexChanged.connect(self.filter)
        self.scope.currentIndexChanged.connect(self._refresh_scope)
        self.reload()

    def reload(self):
        rows, errors = self.archive.load()
        self._set_rows(rows)
        if errors:
            self.show_errors(errors)

    def _set_rows(self, trials):
        self.all_records = self.formal_rows + trials
        self._refresh_scope()

    def _refresh_scope(self, *_args):
        self.batch_mode = self.scope.currentData() == "batch"
        self.kind.setItemText(0, "全部任务" if self.batch_mode else "所有记录")
        display_rows = batch_ledger_rows(self.roster, self.all_records) if self.batch_mode else self.all_records
        self.table_model.replace_rows(display_rows)
        years = set()
        unknown = False
        for entry in self.table_model.entries:
            span = entry.years
            if span is None:
                unknown = True
            else:
                years.update(range(span[0], span[1] + 1))
        previously_selected = self.year.currentData()
        with QSignalBlocker(self.year):
            self.year.clear()
            self.year.addItem("所有年度")
            for year in sorted(years, reverse=True):
                self.year.addItem(f"{year:04d}年", year)
            if unknown:
                self.year.addItem("统计年度不明", UNKNOWN_YEAR)
            self.year.setCurrentIndex(max(0, self.year.findData(previously_selected)))
        self.filter()

    def reset_filters(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.kind), QSignalBlocker(self.year):
            self.search.clear()
            self.kind.setCurrentIndex(0)
            self.year.setCurrentIndex(0)
        self.filter()
        self.search.setFocus()

    def filter(self, *_args):
        self.filtered_model.set_filters(self.search.text(),
                                        self.kind.currentText() if self.kind.currentIndex() else "",
                                        self.year.currentData())
        displayed_rows = [self._row_at(self.filtered_model.index(index, 0))
                             for index in range(self.filtered_model.rowCount())]
        self.clear_filters.setEnabled(bool(self.search.text() or self.kind.currentIndex() or self.year.currentIndex()))
        self.visible_rows = [row for row in displayed_rows if row.key]
        formal = sum(row.kind == "正式记录" for row in self.visible_rows)
        trial = len(self.visible_rows) - formal
        self.coverage = batch_coverage(self.roster, self.all_records, self.visible_rows) if self.batch_mode else None
        if self.coverage:
            done = self.coverage.tasks - self.coverage.missing
            excluded = len(self.coverage.gaps) - self.coverage.missing
            self.count.setText(f"{self.roster.name}　·　名单 {self.coverage.companies} 家，已办理 {done}/{self.coverage.tasks} 项"
                               f"　·　未取得本批记录 {self.coverage.missing} 项\n"
                               f"当前选入 {self.coverage.selected_companies} 家（正式 {formal} 项、仅试算 {trial} 项）"
                               f"　·　筛选排除 {excluded} 项")
        else:
            enterprises = {row.organization.strip() for row in self.visible_rows if row.organization.strip()}
            if not self.table_model.rows:
                message = "暂无可显示的记录。可保存正式评价或归集试算文件。"
            elif not self.visible_rows:
                message = "没有符合条件的记录，请调整条件或清除筛选。"
            else:
                formal = sum(row.kind == "正式记录" for row in self.visible_rows)
                message = (f"共 {len(self.visible_rows)} 条，正式记录 {formal} 条，试算记录 {len(self.visible_rows) - formal} 条，"
                           f"涉及 {len(enterprises)} 个已具名评价对象。")
            self.count.setText(message)
        self.export_button.setEnabled(bool(self.visible_rows))
        self._update_view_button()

    def _row_at(self, index):
        return self.table_model.rows[self.filtered_model.mapToSource(index).row()]

    def _update_view_button(self, *_args):
        selected = self.table.selectionModel().selectedRows()
        self.view_button.setEnabled(bool(selected and self._row_at(selected[0]).key))

    def show_errors(self, errors):
        box = QMessageBox(self)
        box.setWindowTitle("部分试算文件未能读取")
        box.setText(f"有 {len(errors)} 个文件未能读取。展开详细信息可查看文件名与原因。")
        box.setDetailedText("\n".join(errors))
        box.exec()

    def import_trials(self):
        names, _ = QFileDialog.getOpenFileNames(self, "归集已保存的试算记录", "", "试算记录 (*.json)")
        if not names:
            return
        rows, errors = self.archive.import_files([Path(name) for name in names])
        self._set_rows(rows)
        if errors:
            self.show_errors(errors)

    def open_selected(self):
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return
        row = self._row_at(selected[0])
        if not row.key:
            return
        if row.kind == "正式记录":
            if self.batch_mode:
                task = next((task for task in self.roster.rows
                             if task.state == "已完成"
                             and task.organization.strip() == row.organization.strip()
                             and (task.record_kind, task.record_key) == (row.kind, row.key)), None)
                if task is not None:
                    self.batch_result_requested.emit(task.id)
                    return
            owner = self.parentWidget()
            dialogs = [self]
            while owner is not None and not hasattr(owner, "view_record"):
                if isinstance(owner, QDialog):
                    dialogs.append(owner)
                owner = owner.parentWidget()
            if owner is not None:
                for dialog in dialogs:
                    dialog.accept()
                owner.view_record(row.key, ledger=self)
            return
        try:
            record = read_trial(row)
            ResultDialog(record, self.context.application, self).exec()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "试算记录读取失败", trial_read_error(exc))

    def confirm_partial(self):
        box = QMessageBox(self)
        box.setWindowTitle("本次导出未覆盖全部任务")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(self.coverage.summary)
        box.setInformativeText("汇总表将附缺项清单，每份 Word 将注明本次覆盖范围。")
        back = box.addButton("返回补录", QMessageBox.ButtonRole.ActionRole)
        proceed = box.addButton("仅导出选入记录", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() == back:
            self.return_to_batch = True
            self.accept()
        return box.clickedButton() == proceed

    def export(self):
        if not self.visible_rows:
            return
        if self.coverage and self.coverage.gaps and not self.confirm_partial():
            return
        suggested = self.coverage.suggested_filename() if self.coverage else "企业能耗对标_历史记录.zip"
        name, _ = QFileDialog.getSaveFileName(self, "导出企业汇总台账与报告", suggested, "压缩包 (*.zip)")
        if not name:
            return
        target = Path(name)
        try:
            filters = " · ".join((self.kind.currentText(), self.year.currentText(),
                                  self.search.text().strip() or "未限定关键词"))
            if self.coverage:
                failures = self.context.export_management_records(self.visible_rows, target, filters=filters, coverage=self.coverage)
            else:
                failures = self.context.export_management_records(self.visible_rows, target, filters=filters)
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        message = f"已导出 {len(self.visible_rows)} 条记录。"
        if failures:
            message += f"其中 {failures} 条未出具 Word，原因见汇总表。"
        if self.coverage:
            self.show_batch_exported(message + "\n" + self.coverage.summary, target)
        else:
            QMessageBox.information(self, "导出完成", message)

    def show_batch_exported(self, message, target):
        box = QMessageBox(self)
        box.setWindowTitle("部分导出完成" if self.coverage.gaps else "本批次导出完成")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        folder = box.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent.resolve())))
