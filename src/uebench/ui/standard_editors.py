"""桌面标准适配接口和专用表单的保存状态。"""

from dataclasses import dataclass
from typing import Callable

from PySide6.QtWidgets import QDialog

from uebench.domain.models import EvaluationRequest, EvaluationResult, StandardDefinition


class EvaluationEditor:
    """连接专用控件与应用，维护表单对应的最近一次保存状态。"""

    result_section = None
    calculate_label = "计算并判级"
    calculate_label_after_save = "已生成记录"
    save_notice = "计算成功后自动生成一条对标记录"
    repeat_after_save = False
    refresh_readiness_on_input = True
    stale_notice = "数据已修改，请重新计算"

    def __init__(self):
        self.saved_id = None
        self.saved_request = None

    def show(self, visible):
        self.form.setVisible(visible)
        if self.result_section is not None:
            self.result_section.setVisible(visible)

    def set_saved(self, record_id=None, fingerprint=None):
        self.saved_id = record_id
        self.saved_request = fingerprint
        self.view_record.setEnabled(bool(record_id))
        self.export_word.setEnabled(bool(record_id))

    def invalidate(self):
        self.set_saved()
        self.clear_result()
        self.notice.setText(self.stale_notice)
        return self.selected_product_id()

    def selected_product_id(self):
        return None

    def select_product(self, product_id):
        pass

    def activate(self, standard):
        product = self.invalidate()
        self.notice.setText("尚未计算")
        return product

    def load_request(self, request):
        pass

    def check_ready(self, standard):
        ready = self.rule_adopted(standard)
        if not ready and self.saved_id is None:
            self.notice.setText(self.rule_unavailable)
        return ready

    def begin(self, request):
        fingerprint = request.model_dump_json()
        if self.saved_id and self.saved_request == fingerprint:
            return None
        self.set_saved()
        return fingerprint



@dataclass(frozen=True)
class StandardRequirements:
    notice: str
    product_header: str = "产品类型"
    # None 使用通用限值表；空元组表示当前规则不提供可展示的限值。
    rows: tuple[tuple[object, ...], ...] | None = None
    basis: tuple[str, ...] = ()
    headers: tuple[str, ...] | None = None
    row_basis: tuple[str, ...] = ()


@dataclass(frozen=True)
class DesktopStandardAdapter:
    trial_dialog: type[QDialog] | None = None
    editor: type[EvaluationEditor] | None = None
    requirements: Callable[[StandardDefinition], StandardRequirements] | None = None
    scope_text: str | None = None
    report_filename: str | None = None
    history_html: Callable[[object], tuple[str, str] | None] | None = None
    recent_result: Callable[[EvaluationRequest], str | None] | None = None
    history_snapshot_html: Callable[[tuple[EvaluationRequest, EvaluationResult, StandardDefinition], object], tuple[str, str]] | None = None
    primary_evaluation: bool = False
