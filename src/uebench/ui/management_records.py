from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from uebench.application.management_records import COLUMNS, archive_trial, load_ledger, read_trial
from .industry_benchmark import ResultDialog


class ManagementRecordsDialog(QDialog):
    def __init__(self, context, parent):
        super().__init__(parent)
        self.context = context
        self.directory = context.paths.root / "trial-records"
        self.setWindowTitle("企业对标台账")
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("按企业、年度、标准或结果筛选")
        self.kind = QComboBox()
        self.kind.addItems(["所有记录", "正式记录", "试算记录"])
        controls = QHBoxLayout()
        controls.addWidget(self.search, 1)
        controls.addWidget(self.kind)
        layout.addLayout(controls)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table)
        self.count = QLabel()
        layout.addWidget(self.count)
        actions = QHBoxLayout()
        add = QPushButton("归集试算文件")
        add.clicked.connect(self.import_trials)
        view = QPushButton("查看记录")
        view.clicked.connect(self.open_selected)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_selected())
        self.export_button = QPushButton("导出筛选结果（汇总表与 Word）")
        self.export_button.setToolTip("批量归档的试算报告包含保存时的软件追溯信息。")
        self.export_button.clicked.connect(self.export)
        for button in (add, view, self.export_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter)
        self.kind.currentIndexChanged.connect(self.filter)
        self.reload()

    def reload(self):
        self.rows, errors = load_ledger(self.context.application, self.directory)
        self.filter()
        if errors:
            self.show_errors(errors)

    def filter(self):
        query = self.search.text().strip().casefold()
        self.visible_rows = [
            row for row in self.rows if (not self.kind.currentIndex() or row.kind == self.kind.currentText())
            and any(query in value.casefold() for value in row.columns())
        ]
        self.table.setRowCount(len(self.visible_rows))
        for index, row in enumerate(self.visible_rows):
            for col, value in enumerate(row.columns()):
                self.table.setItem(index, col, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        enterprises = {row.organization for row in self.visible_rows if row.organization and row.organization != "未记录"}
        self.count.setText(f"当前筛选共 {len(self.visible_rows)} 条记录，涉及 {len(enterprises)} 个已具名评价对象。")
        self.export_button.setEnabled(bool(self.visible_rows))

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
        errors = []
        for name in names:
            try:
                archive_trial(self.directory, Path(name).read_bytes())
            except (ValueError, OSError) as exc:
                errors.append(f"{Path(name).name}：{exc}")
        self.reload()
        if errors:
            self.show_errors(errors)

    def open_selected(self):
        index = self.table.currentRow()
        if index < 0:
            return
        row = self.visible_rows[index]
        if row.kind == "正式记录":
            self.accept()
            self.parentWidget().view_record(row.key)
            return
        try:
            record = read_trial(Path(row.key))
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
