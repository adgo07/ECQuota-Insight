"""水泥的分线试算和正式评价表单。"""

from shiboken6 import isValid
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from uebench.application.gb16780 import IncompleteCementEvaluationError, RULE_UNAVAILABLE, approved_rule_adopted
from uebench.application.scientific_symbols import symbols_html
from uebench.domain.models import StandardSelectionMode

from .cement_presentation import result_html as cement_result_html
from .cement_trial import CementTrialDialog
from .standard_editors import DesktopStandardAdapter, EvaluationEditor, StandardRequirements
from .gb16780_form import CementForm
from .sectioned_report import structured_history_html


class CementEditor(EvaluationEditor):
    calculate_label = "计算等级"
    save_notice = "全部适用指标完整时自动生成一条对标记录"
    rule_unavailable = RULE_UNAVAILABLE
    rule_adopted = staticmethod(approved_rule_adopted)

    def __init__(self):
        super().__init__()
        self.form = CementForm()
        self.year_input = self.form.year
        self.result_section = QFrame()
        self.result_section.setProperty("class", "card")
        layout = QVBoxLayout(self.result_section)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        self._has_calculated = False
        self._show_issues = False
        self._highlighted_field = None
        self.notice = QLabel("填写上方数据后点击“计算等级”，此处将显示结果与判级依据。")
        self.notice.setWordWrap(True)
        self.issue_list = QTreeWidget()
        self.issue_list.setHeaderLabels(["所在分组", "需补录或修正的字段", "操作"])
        self.issue_list.setAccessibleName("水泥评价待补录项目")
        self.issue_list.setRootIsDecorated(False)
        self.issue_list.header().setStretchLastSection(False)
        self.issue_list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.issue_list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.issue_list.setColumnWidth(2, 100)
        self.issue_list.setMaximumHeight(220)
        self.issue_list.itemActivated.connect(lambda item, _: self.focus_issue(item.data(0, Qt.ItemDataRole.UserRole)))
        self.issue_list.hide()
        self.results = QTextEdit()
        self.results.setAccessibleName("水泥分线能耗等级结果")
        self.results.setReadOnly(True)
        self.results.setMinimumHeight(300)
        layout.addWidget(self.notice)
        layout.addWidget(self.issue_list)
        layout.addWidget(self.results)
        self.results.hide()
        actions = QHBoxLayout()
        actions.addStretch()
        self.view_record = QPushButton("查看对标记录")
        self.export_word = QPushButton("导出报告（Word）")
        actions.addWidget(self.view_record)
        actions.addWidget(self.export_word)
        layout.addLayout(actions)
        self.set_saved()

    _focus_border = '\n*[cementIssue="true"]:focus { border: 2px solid #A6252C; }'

    def _clear_highlight(self):
        field = self._highlighted_field
        if field is not None and isValid(field):
            field.setProperty("cementIssue", False)
            if field.styleSheet().endswith(self._focus_border):
                field.setStyleSheet(field.styleSheet().removesuffix(self._focus_border))
        self._highlighted_field = None

    def focus_issue(self, issue):
        self._clear_highlight()
        field = issue.field
        self._highlighted_field = field
        field.setProperty("cementIssue", True)
        field.setStyleSheet(field.styleSheet() + self._focus_border)
        issue.focus()

    def clear_result(self):
        self._clear_highlight()
        self.results.clear()
        self.results.hide()
        self.issue_list.clear()
        self.issue_list.hide()

    def invalidate(self):
        self.set_saved()
        self.clear_result()
        self.notice.setText("数据已修改，请重新计算；尚未生成新记录。" if self._has_calculated
                            else "填写上方数据后点击“计算等级”，此处将显示结果与判级依据。")
        if self._show_issues:
            self._list_issues(list(self.form.validation_issues()))
        return self.selected_product_id()

    def activate(self, standard):
        self._has_calculated = False
        self._show_issues = False
        return self.invalidate()

    def _list_issues(self, issues):
        self.issue_list.clear()
        for issue in issues:
            item = QTreeWidgetItem(self.issue_list, [issue.group, issue.message, ""])
            item.setData(0, Qt.ItemDataRole.UserRole, issue)
            item.setToolTip(1, issue.message)
            item.setSizeHint(2, self.view_record.sizeHint())
            button = QPushButton("去填写")
            button.setAccessibleName(f"{issue.group} · {issue.message} · 去填写")
            button.clicked.connect(lambda _=False, problem=issue: self.focus_issue(problem))
            self.issue_list.setItemWidget(item, 2, button)
        self.issue_list.setVisible(bool(issues))

    def collect_request(self, selection_mode):
        return self.form.collect(selection_mode)

    def calculate(self, application, standard, selection_mode, request):
        self._has_calculated = True
        issues = list(self.form.validation_issues()) if request is None else []
        self._show_issues = bool(issues)
        self._list_issues(issues)
        try:
            request = request or self.collect_request(selection_mode)
            fingerprint = self.begin(request)
            if fingerprint is None:
                return None
            is_preview = request.selection_mode is StandardSelectionMode.FUTURE
            result = (application.preview_evaluation(request) if is_preview else application.evaluate(request))
        except IncompleteCementEvaluationError as exc:
            self.results.setHtml(cement_result_html(exc.preview_result))
            self.results.show()
            self.notice.setTextFormat(Qt.TextFormat.RichText)
            self.notice.setText(symbols_html("部分预览：未生成记录，不能作为结论。" + "；".join(exc.problems)))
            return self.notice
        except (ValueError, TypeError, LookupError) as exc:
            self.results.clear()
            self.results.hide()
            self.notice.setTextFormat(Qt.TextFormat.RichText)
            self.notice.setText(symbols_html(f"未生成记录：{exc}"))
            return self.notice
        self._show_issues = False
        self._list_issues([])
        self.results.setHtml(cement_result_html(result))
        self.results.show()
        if is_preview:
            self.notice.setText("预览完成，未生成正式记录。")
        else:
            self.set_saved(result.evaluation_id, fingerprint)
            self.notice.setText("各适用指标已完整判级，已生成一条对标记录。")
        return self.notice


def cement_requirements(_standard):
    return StandardRequirements("可按生产线试算熟料、水泥和制备工段的适用指标。")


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
