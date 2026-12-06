from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHeaderView, QInputDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QTableView, QVBoxLayout,
)

from uebench.application.management_records import COLUMNS, formal_ledger_rows, ledger_period_years, read_trial
from .presentation import format_local_datetime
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
            value = self.display_rows[index.row()][index.column()]
            if role == Qt.ItemDataRole.DisplayRole:
                row = self.rows[index.row()]
                if index.column() == 4 and row.kind == "试算记录":
                    return f"试算 · {value}"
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
        self._query = ""
        self._kind = ""
        self._names = frozenset()
        self._year = None
        self.setSourceModel(model)

    def set_filters(self, query, kind, year, names=frozenset()):
        self.beginFilterChange()
        self._names = names
        self._query, self._kind, self._year = query, kind, year
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, source_row, _parent):
        source = self.sourceModel()
        if self._names and source.rows[source_row].organization.strip() not in self._names:
            return False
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
        self.resize(min(1200, self.screen().availableGeometry().width() - 32), min(700, self.screen().availableGeometry().height() - 64))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        heading = QLabel("企业评价汇总")
        heading.setProperty("class", "sectionTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(heading, 1)
        self.names = getattr(parent, "ledger_company_names", ())
        self.names_button = QPushButton("按企业名单核对")
        self.names_button.clicked.connect(self.edit_names)
        self.missing_button = QPushButton()
        self.missing_button.setProperty("role", "primary")
        self.missing_button.clicked.connect(self.show_missing)
        title_row.addWidget(self.missing_button)
        title_row.addWidget(self.names_button)
        layout.addLayout(title_row)
        self.count = QLabel()
        layout.addWidget(self.count)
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
        self.table.selectionModel().selectionChanged.connect(self._update_view_button)
        self.export_button = QPushButton("导出当前汇总及 Word 报告")
        self.export_button.setToolTip("批量归档的试算报告包含保存时的软件追溯信息。")
        self.export_button.clicked.connect(self.export)
        self.export_button.setProperty("role", "primary")
        for button in (add, self.view_button, self.export_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter)
        self.kind.currentIndexChanged.connect(self.filter)
        self.year.currentIndexChanged.connect(self.filter)
        self.reload()

    def edit_names(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "按企业名单核对", "从表格复制企业名称，每行一家。按全名匹配，可配合年度和记录类型筛选。"
            "\n名单在本次运行期间保留；清空可恢复查看全部企业。",
            "\n".join(self.names),
        )
        if ok:
            self.names = tuple(dict.fromkeys(line.strip() for line in text.splitlines() if line.strip()))
            if self.parentWidget() is not None:
                self.parentWidget().ledger_company_names = self.names
            self.filter()

    def show_missing(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("当前筛选未匹配的企业")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("选择企业，复制名称并到标准库开始评价。"))
        companies = QListWidget()
        companies.addItems(self.missing_names)
        companies.setCurrentRow(0)
        layout.addWidget(companies)
        start = QPushButton("复制企业名称并选择标准")
        start.setProperty("role", "primary")
        start.clicked.connect(dialog.accept)
        layout.addWidget(start)
        if dialog.exec() and companies.currentItem():
            QApplication.clipboard().setText(companies.currentItem().text())
            self.accept()
            window = self.parentWidget()
            window.navigate("standards")
            window._clear_standard_filters()
            window.standard_search.setFocus()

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
                                        self.year.currentData(), set(self.names))
        self.visible_rows = [self._row_at(self.filtered_model.index(index, 0))
                             for index in range(self.filtered_model.rowCount())]
        enterprises = {row.organization.strip() for row in self.visible_rows if row.organization.strip()}
        self.missing_names = [name for name in self.names if name not in enterprises]
        self.missing_button.setVisible(bool(self.missing_names))
        self.missing_button.setText(f"查看未匹配 {len(self.missing_names)} 家")
        self.names_button.setText(f"编辑名单（{len(self.names)} 家）" if self.names else "按企业名单核对")
        formal = sum(row.kind == "正式记录" for row in self.visible_rows)
        self.count.setText(f"当前范围　{len(enterprises)} 个已具名评价对象　·　{len(self.visible_rows)} 条记录"
                           f"　　 正式 {formal} 条　 /　 试算 {len(self.visible_rows) - formal} 条")
        if self.names:
            self.count.setText(f"名单 {len(self.names)} 家　·　当前筛选有记录 {len(enterprises)} 家　·　"
                               f"未匹配 {len(self.missing_names)} 家　　 正式 {formal} 条　 /　 试算 {len(self.visible_rows)-formal} 条")
        self.export_button.setText(f"导出当前 {len(self.visible_rows)} 条（汇总表与 Word）")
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
