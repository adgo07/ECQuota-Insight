from PySide6.QtWidgets import QScrollArea, QVBoxLayout

from uebench.application.cement_trial import assess_cement
from uebench.domain.models import StandardSelectionMode
from .gb16780_form import CementForm
from .industry_benchmark import TrialDialog, ResultDialog, add_calculation_actions, note


class CementTrialDialog(TrialDialog):
    def __init__(self, standard, writer, parent=None):
        super().__init__(parent)
        self.standard, self.writer = standard, writer
        self.setWindowTitle(f"{standard.number} · 水泥分线试算")
        self.resize(820, 690)
        layout = QVBoxLayout(self)
        self.form = CementForm()
        self._unsaved = False
        self.form.changed.connect(self._mark_unsaved)
        scroll = QScrollArea()
        scroll.setAccessibleName("水泥分线试算输入")
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.form)
        layout.addWidget(scroll)
        self.error = note("")
        layout.addWidget(self.error)
        add_calculation_actions(layout, self.run, self.open_saved)

    def _mark_unsaved(self):
        self._unsaved = True

    def has_unsaved_inputs(self):
        return self._unsaved

    def run(self):
        try:
            result = assess_cement(self.standard, self.form.collect(StandardSelectionMode.CURRENT))
        except (ValueError, OSError) as exc:
            self.error.setText(str(exc))
            return
        self.error.clear()
        dialog = ResultDialog(result, self.writer, self, new_result=True)
        dialog.exec()
        if dialog.saved:
            self._unsaved = False
