from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from uebench.application.management_records import COLUMNS, formal_ledger_rows, ledger_period_years, read_trial
from .industry_benchmark import ResultDialog
from .wheel_safe_combo import WheelSafeComboBox


UNKNOWN_YEAR = 0


class LedgerTableModel(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.display_rows = []
        self.searchable = []
        self.years = []

    def replace_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.display_rows = [row.columns() for row in rows]
        self.searchable = [tuple(value.casefold() for value in (row.organization, row.standard, row.result))
                           for row in rows]
        self.years = [ledger_period_years(row.period) for row in rows]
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
        self._query = ""
        self._kind = ""
        self._year = None
        self.setSourceModel(model)

    def set_filters(self, query, kind, year):
        self.beginFilterChange()
        self._query, self._kind, self._year = query, kind, year
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, source_row, _parent):
        source = self.sourceModel()
        if self._kind and source.rows[source_row].kind != self._kind:
            return False
        if self._year is not None:
            span = source.years[source_row]
            if span is None:
                if self._year != UNKNOWN_YEAR:
                    return False
            elif not span[0] <= self._year <= span[1]:
                return False
        return not self._query or any(self._query in value for value in source.searchable[source_row])


class ManagementRecordsDialog(QDialog):
    def __init__(self, context, parent):
        super().__init__(parent)
        self.context = context
        self.archive = context.trial_archive
        self.formal_rows = formal_ledger_rows(context.application.list_ledger_evaluations())
        self.setWindowTitle("企业对标台账")
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("按企业、标准或结果筛选")
        self.search.setAccessibleName("按企业、标准或结果筛选")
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
        layout.addLayout(controls)
        self.table = QTableView()
        self.table_model = LedgerTableModel(self)
        self.filtered_model = LedgerFilter(self.table_model, self)
        self.table.setModel(self.filtered_model)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((94, 160, 160, 240, 200, 196)):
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
        for span in self.table_model.years:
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

    def filter(self, *_args):
        self.filtered_model.set_filters(self.search.text().strip().casefold(),
                                        self.kind.currentText() if self.kind.currentIndex() else "",
                                        self.year.currentData())
        self.visible_rows = [self._row_at(self.filtered_model.index(index, 0))
                             for index in range(self.filtered_model.rowCount())]
        enterprises = {row.organization.strip() for row in self.visible_rows if row.organization.strip()}
        self.count.setText(f"当前筛选共 {len(self.visible_rows)} 条记录，涉及 {len(enterprises)} 个已具名评价对象。")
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
            self.parentWidget().view_record(row.key)
            return
        try:
            record = read_trial(row)
            ResultDialog(record, self.context.word_report_writer, self).exec()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "试算记录读取失败", str(exc))

    def export(self):
        name, _ = QFileDialog.getSaveFileName(self, "导出台账与报告", "企业能耗对标.zip", "压缩包 (*.zip)")
        if not name:
            return
        try:
            failures = self.context.export_management_records(self.visible_rows, Path(name))
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "导出完成", f"已导出 {len(self.visible_rows)} 条记录。"
                                + (f"其中 {failures} 条未出具 Word，原因见汇总表。" if failures else ""))
