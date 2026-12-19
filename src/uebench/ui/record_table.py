"""记录列表按可用宽度分配长文本列；窄窗保留表内横向滚动。"""
from PySide6.QtCore import Qt, QRect
from PySide6.QtWidgets import QTableWidget, QStyleOptionViewItem, QStyle


class ResponsiveTable(QTableWidget):
    minimum_widths = ()
    width_weights = ()
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setObjectName("compactBusinessTable")
        self.setStyleSheet("""
            QTableWidget#compactBusinessTable { font-size: 13px; }
            QTableWidget#compactBusinessTable::item { padding: 6px; }
            QTableWidget#compactBusinessTable QHeaderView::section { font-size: 13px; padding: 8px 6px; }
            QTableWidget#compactBusinessTable QPushButton { font-size: 13px; padding: 6px 12px; }
        """)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        if self.columnCount() != len(self.minimum_widths):
            return
        widths = list(self.minimum_widths)
        spare = max(0, self.viewport().width() - sum(widths))
        remaining = spare
        for i, weight in enumerate(self.width_weights):
            share = spare * weight // sum(self.width_weights)
            widths[i] += share
            remaining -= share
        widths[1] += remaining
        for column, width in enumerate(widths):
            if self.columnWidth(column) != width:
                self.setColumnWidth(column, width)
        self.resizeRowsToContents()
        for row in range(self.rowCount()):
            height = max(48, self.rowHeight(row))
            # 仅长文本使用实际delegate字体/文字区域，并留一行安全余量。
            # 默认sizeHint与整列字体测量会遗漏居中绘制的最后一行；普通行保持48。
            for column in range(self.columnCount()):
                item = self.item(row, column)
                if item:
                    index = self.model().index(row, column)
                    option = QStyleOptionViewItem()
                    self.initViewItemOption(option)
                    self.itemDelegateForIndex(index).initStyleOption(option, index)
                    option.rect = QRect(0, 0, widths[column], self.rowHeight(row))
                    text_rect = self.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, self)
                    text_width = max(1, min(text_rect.width(), widths[column] - 16))
                    if option.fontMetrics.horizontalAdvance(item.text()) <= text_width and "\n" not in item.text():
                        continue
                    rect = option.fontMetrics.boundingRect(
                        QRect(0, 0, text_width, 100000), Qt.TextFlag.TextWordWrap, item.text(),
                    )
                    padding = max(16, option.rect.height() - text_rect.height())
                    height = max(height, rect.height() + padding + option.fontMetrics.lineSpacing())
            self.setRowHeight(row, height)


class RecordTable(ResponsiveTable):
    minimum_widths = (102, 96, 230, 94, 72, 160, 88)
    width_weights = (2, 0, 6, 0, 0, 0, 0)

    def fit_columns(self):
        has_breakdown = any(self.item(row, 4) and self.item(row, 4).text() == "分项结果"
                            for row in range(self.rowCount()))
        self.width_weights = (2, 0, 1, 5, 0, 0, 0) if has_breakdown else (2, 0, 6, 0, 0, 0, 0)
        super().fit_columns()
        if self.columnCount() == len(self.minimum_widths):
            header = self.horizontalHeader()
            action = self.columnCount() - 1
            target = 1 if self.viewport().width() < sum(self.minimum_widths) else action
            if header.visualIndex(action) != target:
                header.moveSection(header.visualIndex(action), target)


class StandardTable(ResponsiveTable):
    minimum_widths = (120, 240, 145, 92, 147)
    width_weights = (1, 7, 2, 1, 2)


class HomeRecentTable(ResponsiveTable):
    minimum_widths = (110, 96, 130, 180, 160, 88)
    width_weights = (3, 1, 0, 3, 0, 0)

    def fit_columns(self):
        super().fit_columns()
        if self.columnCount() != len(self.minimum_widths):
            return
        scroll = self.horizontalScrollBar().sizeHint().height() if sum(self.columnWidth(i) for i in range(self.columnCount())) > self.viewport().width() else 0
        self.setFixedHeight(self.horizontalHeader().sizeHint().height() + sum(self.rowHeight(i) for i in range(self.rowCount())) + scroll + 4)
