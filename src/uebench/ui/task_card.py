"""键盘可操作的首页任务卡。"""
from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QPainter, QIcon
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget, QGridLayout


class IconLabel(QLabel):
    def __init__(self, icon):
        super().__init__()
        self.icon = icon
        self.setFixedSize(24, 24)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.icon.paint(painter, QRect(0, 0, 24, 24), Qt.AlignmentFlag.AlignCenter,
                        QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)


class TaskCard(QPushButton):
    def __init__(self, title, icon, *, emphasized=False, detail=""):
        super().__init__()
        self.setAccessibleName(title)
        self.setProperty("role", "task")
        if emphasized:
            self.setObjectName("standardTask")
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 22, 22, 22)
        body.setSpacing(10)
        image = IconLabel(icon)
        heading = QLabel(title)
        heading.setProperty("class", "taskTitle")
        for label in (image, heading):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setWordWrap(True)
            body.addWidget(label)
        if detail:
            caption = QLabel(detail)
            caption.setWordWrap(True)
            caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            caption.setStyleSheet("color: #D9EBF7;" if emphasized else "color: #466078;")
            body.addWidget(caption)
            self.setAccessibleDescription(detail)
        body.addStretch()
        self.setMinimumHeight(132)


class TaskCardGrid(QWidget):
    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(16)
        self.cards = []
        self.columns = 0

    def add_card(self, card):
        self.cards.append(card)
        self.columns = 0
        self._reflow()

    def _reflow(self):
        columns = 4 if self.width() >= 940 else 2 if self.width() >= 480 else 1
        if columns == self.columns:
            return
        self.columns = columns
        for card in self.cards:
            self.grid.removeWidget(card)
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // columns, index % columns)
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, int(column < columns))

    def resizeEvent(self, event):
        self._reflow()
        super().resizeEvent(event)
