from PySide6.QtWidgets import QDialog, QScrollArea, QVBoxLayout

from uebench.application.cement_trial import assess_cement
from uebench.domain.models import StandardSelectionMode
from .gb16780_form import CementForm
from .industry_benchmark import IndustryDialog, ResultDialog, add_calculation_actions, note


class CementTrialDialog(QDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard, self.writer = standard, writer
        self.setWindowTitle(f"{standard.number} · 水泥分线试算")
        self.resize(820, 690)
        layout = QVBoxLayout(self)
        self.form = CementForm(formal=False)
        scroll = QScrollArea()
        scroll.setAccessibleName("水泥分线试算输入")
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.form)
        layout.addWidget(scroll)
        self.error = note("")
        layout.addWidget(self.error)
        add_calculation_actions(layout, self.run, self.open_saved)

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
