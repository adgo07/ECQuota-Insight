"""水泥的分线试算和隔离开发评价表单。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout

from uebench.application.gb16780 import IncompleteCementEvaluationError
from uebench.application.scientific_symbols import symbols_html
from uebench.domain.gb16780 import adopted as cement_rule_adopted
from uebench.domain.models import StandardSelectionMode

from .cement_presentation import result_html as cement_result_html
from .cement_trial import CementTrialDialog
from .standard_editors import DesktopStandardAdapter, EvaluationEditor, StandardRequirements
from .gb16780_form import CementForm
from .sectioned_report import structured_history_html


class CementEditor(EvaluationEditor):
    calculate_label = "计算等级"
    save_notice = "全部适用指标完整时自动生成一条对标记录"
    rule_unavailable = "配套水泥规则尚未采用V1.2，不能计算；请等待完整配套版本。"
    rule_adopted = staticmethod(cement_rule_adopted)
    legacy_widgets = {
        "cement_form": "form", "cement_result_section": "result_section", "cement_notice": "notice",
        "cement_results": "results", "cement_view_record": "view_record", "cement_export_word": "export_word",
    }

    def __init__(self):
        super().__init__()
        self.form = CementForm()
        self.result_section = QFrame()
        self.result_section.setProperty("class", "card")
        layout = QVBoxLayout(self.result_section)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        self.notice = QLabel("填写原始明细后计算等级")
        self.notice.setWordWrap(True)
        self.results = QTextEdit()
        self.results.setReadOnly(True)
        self.results.setMinimumHeight(300)
        layout.addWidget(self.notice)
        layout.addWidget(self.results)
        actions = QHBoxLayout()
        actions.addStretch()
        self.view_record = QPushButton("查看对标记录")
        self.export_word = QPushButton("导出报告（Word）")
        actions.addWidget(self.view_record)
        actions.addWidget(self.export_word)
        layout.addLayout(actions)
        self.set_saved()

    def clear_result(self):
        self.results.clear()

    def collect_request(self, selection_mode):
        return self.form.collect(selection_mode)

    def calculate(self, application, standard, selection_mode, request):
        try:
            request = request or self.collect_request(selection_mode)
            fingerprint = self.begin(request)
            if fingerprint is None:
                return None
            is_preview = request.selection_mode is StandardSelectionMode.FUTURE
            result = (application.preview_evaluation(request) if is_preview else application.evaluate(request))
        except IncompleteCementEvaluationError as exc:
            self.results.setHtml(cement_result_html(exc.preview_result))
            self.notice.setTextFormat(Qt.TextFormat.RichText)
            self.notice.setText(symbols_html("部分预览，尚未生成记录。" + "；".join(exc.problems)))
            return None
        except (ValueError, TypeError, LookupError) as exc:
            self.clear_result()
            self.notice.setTextFormat(Qt.TextFormat.RichText)
            self.notice.setText(symbols_html(f"未生成记录：{exc}"))
            return None
        self.results.setHtml(cement_result_html(result))
        if is_preview:
            self.notice.setText("预览完成，未生成正式记录。")
        else:
            self.set_saved(result.evaluation_id, fingerprint)
            self.notice.setText("各适用指标已完整判级，已生成一条对标记录。")
        return self.notice


def cement_requirements(_standard):
    return StandardRequirements("按指标试算可按冻结映射 V1.2 分线计算熟料、水泥和制备工段指标。")


def cement_recent_result(request):
    if request.cement_lines:
        return f"{len(request.cement_lines)} 条生产线 · 分项能耗等级"
    return None


DESKTOP_ADAPTER = DesktopStandardAdapter(
    trial_dialog=CementTrialDialog,
    editor=CementEditor,
    requirements=cement_requirements,
    report_filename="水泥分线能耗等级评价报告.docx",
    history_html=structured_history_html,
    recent_result=cement_recent_result,
)
