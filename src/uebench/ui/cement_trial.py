from PySide6.QtWidgets import QDialog, QPushButton, QScrollArea, QVBoxLayout

from uebench.application.cement_trial import assess_cement
from uebench.domain.models import StandardSelectionMode
from .gb16780_form import CementForm
from .industry_benchmark import IndustryDialog, ResultDialog, note


class CementTrialDialog(QDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard, self.writer = standard, writer
        self.setWindowTitle(f"{standard.number} · 水泥分线试算")
        self.resize(820, 690)
        layout = QVBoxLayout(self)
        self.form = CementForm()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.form)
        layout.addWidget(scroll)
        self.error = note("")
        layout.addWidget(self.error)
        for text, action in (("打开已保存试算", self.open_saved), ("计算并查看结果", self.run)):
            button = QPushButton(text)
            button.clicked.connect(action)
            layout.addWidget(button)

    def open_saved(self):
        IndustryDialog.open_saved(self)

    def run(self):
        try:
            result = assess_cement(self.standard, self.form.collect(StandardSelectionMode.CURRENT))
        except (ValueError, OSError) as exc:
            self.error.setText(str(exc))
            return
        self.error.clear()
        ResultDialog(result, self.writer, self, new_result=True).exec()
