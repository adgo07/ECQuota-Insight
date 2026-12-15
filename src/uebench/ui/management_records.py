from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from uebench.application.management_records import COLUMNS, formal_ledger_rows, read_trial, trial_read_error
from uebench.application.ledger_query import LedgerEntry, LedgerQuery, UNKNOWN_YEAR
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
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.display_rows[index.row()][index.column()]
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
    def __init__(self, context, parent):
        super().__init__(parent)
        self.context = context
        self.archive = context.trial_archive
        self.formal_rows = formal_ledger_rows(context.application.list_ledger_evaluations())
        self.setWindowTitle("企业对标台账")
        self.resize(1080, 600)
        layout = QVBoxLayout(self)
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
        self.table_model = LedgerTableModel(self)
        self.filtered_model = LedgerFilter(self.table_model, self)
        self.table.setModel(self.filtered_model)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((80, 144, 144, 228, 196, 172)):
            self.table.setColumnWidth(column, width)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table)
        self.count = QLabel()
        layout.addWidget(self.count)
        actions = QHBoxLayout()
        add = QPushButton("归集试算文件")
        add.clicked.connect(self.import_trials)
        self.view_button = QPushButton("查看记录")
        self.view_button.setEnabled(False)
        self.view_button.clicked.connect(self.open_selected)
        self.table.doubleClicked.connect(lambda *_: self.open_selected())
        self.table.selectionModel().selectionChanged.connect(self._update_view_button)
        self.export_button = QPushButton("导出筛选结果（汇总表与 Word）")
        self.export_button.setToolTip("批量归档的试算报告包含保存时的软件追溯信息。")
        self.export_button.clicked.connect(self.export)
        for button in (add, self.view_button, self.export_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter)
        self.kind.currentIndexChanged.connect(self.filter)
        self.year.currentIndexChanged.connect(self.filter)
        self.reload()

    def reload(self):
        rows, errors = self.archive.load()
        self._set_rows(rows)
        if errors:
            self.show_errors(errors)

    def _set_rows(self, trials):
        self.table_model.replace_rows(self.formal_rows + trials)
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
        self.visible_rows = [self._row_at(self.filtered_model.index(index, 0))
                             for index in range(self.filtered_model.rowCount())]
        enterprises = {row.organization.strip() for row in self.visible_rows if row.organization.strip()}
        self.clear_filters.setEnabled(bool(self.search.text() or self.kind.currentIndex() or self.year.currentIndex()))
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
        self.view_button.setEnabled(self.table.selectionModel().hasSelection())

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
        if row.kind == "正式记录":
            self.accept()
            self.parentWidget().view_record(row.key, ledger=self)
            return
        try:
            record = read_trial(row)
            ResultDialog(record, self.context.word_report_writer, self).exec()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "试算记录读取失败", trial_read_error(exc))

    def export(self):
        name, _ = QFileDialog.getSaveFileName(self, "导出台账与报告", "企业能耗对标.zip", "压缩包 (*.zip)")
        if not name:
            return
        try:
            filters = " · ".join((self.kind.currentText(), self.year.currentText(),
                                  self.search.text().strip() or "未限定关键词"))
            failures = self.context.export_management_records(self.visible_rows, Path(name), filters=filters)
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "导出完成", f"已导出 {len(self.visible_rows)} 条记录。"
                                + (f"其中 {failures} 条未出具 Word，原因见汇总表。" if failures else ""))
