"""GB 29446 选煤电力单耗的桌面适配。"""

import logging
from datetime import date
from decimal import Decimal
from html import escape

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from uebench.application.benchmark_display import RESULT_INK, result_tone
from uebench.application.gb29446 import (
    GB29446_PERIOD_OPTIONS, GB29446_STANDARD_ID, decode_period_notes, encode_period_notes,
    period_year, valid_period_year,
)
from uebench.application.reporting import (
    PERIOD_LABEL, STATISTICS_SCOPE, build_report_view, gb29446_business_labels, render_gb29446_warning,
)
from uebench.application.scientific_symbols import symbols_html
from uebench.domain.models import (
    EvaluationRequest, EvaluationResult, Grade, IndicatorResult, InputMode, InputValue, StandardDefinition,
    StandardSelectionMode, parse_decimal,
)

from .responsive_fields import ResponsiveFields
from .numeric_feedback import DecimalField
from .record_presentation import history_basics, section, snapshot_history_html
from .result_checks import COAL_CHECK, quantity_check
from .standard_editors import DesktopStandardAdapter, EvaluationEditor, StandardRequirements
from .wheel_safe_combo import WheelSafeComboBox


GB29446_RULE_INCOMPATIBLE_MESSAGE = "标准规则数据不完整或版本不兼容，请安装完整的新版本后再评价。"
_LOGGER = logging.getLogger(__name__)
_rich_text = symbols_html


def _rich_label(value):
    label = QLabel(symbols_html(value))
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def card():
    frame = QFrame()
    frame.setProperty("class", "card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(12)
    return frame, layout


class CoalForm(QWidget):
    changed = Signal()


class CoalWidgets:
    """组织选煤专页的录入与结果控件。"""

    def __init__(self):
        self.gb29446_form_container = CoalForm()
        gb_form = QFormLayout(self.gb29446_form_container)
        gb_form.setContentsMargins(0, 0, 0, 0)
        #: 兼容性降级时需要按“行”隐藏煤种/选煤工艺/折算系数输入项。
        self.gb29446_form_layout = gb_form
        self.gb29446_organization = QLineEdit()
        self.gb29446_organization.setAccessibleName("企业名称")
        self.gb29446_year = QLineEdit(str(date.today().year))
        self.gb29446_year.setAccessibleName("统计年度")
        self.gb29446_period = WheelSafeComboBox()
        self.gb29446_period.setAccessibleName(PERIOD_LABEL)
        for period in GB29446_PERIOD_OPTIONS:
            self.gb29446_period.addItem(period, period)
        self.gb29446_custom_period = QLineEdit()
        self.gb29446_custom_period.setAccessibleName("自定义统计期")
        self.gb29446_custom_period.setPlaceholderText(f"填写{PERIOD_LABEL}，例如：第一季度")
        self.gb29446_custom_period.setVisible(False)
        self.gb29446_coal_type = QComboBox()
        self.gb29446_coal_buttons = QWidget()
        self.gb29446_coal_buttons.setAccessibleName("选煤企业类型")
        coal_layout = QHBoxLayout(self.gb29446_coal_buttons)
        coal_layout.setContentsMargins(0, 0, 0, 0)
        self.coal_button_group = QButtonGroup(self.gb29446_form_container)
        for name in ("炼焦煤", "动力煤"):
            radio = QRadioButton(name)
            self.coal_button_group.addButton(radio)
            coal_layout.addWidget(radio)
            radio.clicked.connect(lambda _=False, name=name: self.gb29446_coal_type.setCurrentIndex(self.gb29446_coal_type.findText(name)))
        coal_layout.setSpacing(28)
        coal_layout.addStretch()
        self.gb29446_process = WheelSafeComboBox()
        self.gb29446_process.setAccessibleName("选煤工艺类型")
        self.gb29446_electricity = DecimalField("统计期内选煤电力消耗量", domain="positive", required=True)
        self.gb29446_raw_coal = DecimalField("统计期内入选原煤量", domain="positive", required=True)
        self.gb29446_factor = QLineEdit()
        self.gb29446_factor.setAccessibleName("选煤工艺类型折算系数")
        self.gb29446_factor.setAccessibleDescription("根据所选工艺匹配附录 A 表 A.1。")
        self.gb29446_factor.setReadOnly(True)
        self.gb29446_factor.setPlaceholderText("待选择工艺")
        self.gb29446_factor.setFixedWidth(150)
        self.gb29446_factor.setStyleSheet("QLineEdit { border: none; background: transparent; padding: 0; font-size: 20px; font-weight: 600; }")
        self.gb29446_notes = QLineEdit()
        self.gb29446_notes.setPlaceholderText("可选")
        period_row = QWidget()
        period_layout = QVBoxLayout(period_row)
        period_layout.setContentsMargins(0, 0, 0, 0)
        period_layout.setSpacing(4)
        period_layout.addWidget(self.gb29446_period)
        period_layout.addWidget(self.gb29446_custom_period)
        self.gb29446_coal_type.setParent(self.gb29446_form_container)
        self.gb29446_coal_type.hide()
        basic_heading = QLabel("基本信息")
        basic_heading.setProperty("class", "sectionTitle")
        gb_form.addRow(basic_heading)
        basic_fields = ResponsiveFields([
            ("企业名称", self.gb29446_organization, False),
            ("统计年度", self.gb29446_year, False),
            (PERIOD_LABEL, period_row, False),
        ])
        basic_fields.labels[period_row].setBuddy(self.gb29446_period)
        gb_form.addRow(basic_fields)
        business_heading = QLabel("业务数据")
        business_heading.setProperty("class", "sectionTitle")
        gb_form.addRow(business_heading)
        self.gb29446_business_fields = ResponsiveFields([
            ("选煤企业类型", self.gb29446_coal_buttons, True),
            ("选煤工艺类型", self.gb29446_process, True),
            ("选煤工艺类型折算系数 k · 来源：附录A 表A.1", self.gb29446_factor, True),
            ("统计期内选煤电力消耗量 E<sub>d</sub>（kW·h）", self.gb29446_electricity.feedback_widget, False),
            ("统计期内入选原煤量 m（t）", self.gb29446_raw_coal.feedback_widget, False),
        ])
        self.gb29446_business_fields.labels[self.gb29446_electricity.feedback_widget].setBuddy(self.gb29446_electricity)
        self.gb29446_business_fields.labels[self.gb29446_raw_coal.feedback_widget].setBuddy(self.gb29446_raw_coal)
        gb_form.addRow(self.gb29446_business_fields)
        self.gb29446_field_error = QLabel("")
        self.gb29446_field_error.setWordWrap(True)
        self.gb29446_field_error.setStyleSheet("color: #B9484A;")
        gb_form.addRow(self.gb29446_field_error)
        self.gb29446_notes.setParent(self.gb29446_form_container)
        self.gb29446_notes.hide()
        self.gb29446_form_container.setStyleSheet("QWidget { background: white; }")
        # 规则数据不完整/版本不兼容时的显式中文提示；正常 r2 规则下始终隐藏。
        self.gb29446_incompatibility_message = QLabel(GB29446_RULE_INCOMPATIBLE_MESSAGE)
        self.gb29446_incompatibility_message.setObjectName("gb29446RuleIncompatibleMessage")
        self.gb29446_incompatibility_message.setWordWrap(True)
        self.gb29446_incompatibility_message.setStyleSheet("color: #B9484A; font-weight: bold;")
        self.gb29446_incompatibility_message.setVisible(False)
        gb_form.addRow(self.gb29446_incompatibility_message)
        self.gb29446_result_section, gb_result_section_layout = card()
        self.gb29446_result_heading = result_heading = QLabel("对标结果")
        result_heading.setProperty("class", "sectionTitle")
        gb_result_section_layout.addWidget(result_heading)
        self.gb29446_result_card = QFrame()
        self.gb29446_result_card.setObjectName("card")
        gb29446_layout = QVBoxLayout(self.gb29446_result_card)
        gb29446_layout.setContentsMargins(0, 0, 0, 0)
        gb29446_layout.setSpacing(14)
        metrics = QHBoxLayout()
        ed_card = QWidget()
        ed_card.setObjectName("coreMetric")
        ed_layout = QVBoxLayout(ed_card)
        ed_layout.setContentsMargins(0, 0, 0, 0)
        ed_layout.addWidget(_rich_label("选煤电力单耗 e_d"))
        self.gb29446_result_ed = QLabel("— kW·h/t")
        self.gb29446_result_ed.setProperty("class", "metric")
        ed_layout.addWidget(self.gb29446_result_ed)
        grade_card = QWidget()
        grade_card.setObjectName("coreMetric")
        grade_layout = QVBoxLayout(grade_card)
        grade_layout.setContentsMargins(0, 0, 0, 0)
        grade_layout.addWidget(QLabel("电耗等级"))
        self.gb29446_result_grade = QLabel("—")
        self.gb29446_result_grade.setProperty("class", "metric")
        grade_layout.addWidget(self.gb29446_result_grade)
        metrics.addWidget(ed_card)
        metrics.addWidget(grade_card)
        self.gb29446_metrics = QWidget()
        self.gb29446_metrics.setObjectName("coreMetrics")
        self.gb29446_metrics.setMinimumHeight(90)
        metrics.setContentsMargins(0, 0, 0, 0)
        self.gb29446_metrics.setLayout(metrics)
        gb29446_layout.addWidget(self.gb29446_metrics)
        self.gb29446_metrics.hide()
        self.gb29446_next_company = QPushButton("评价下一家选煤企业")
        self.gb29446_next_company.hide()
        self.gb29446_next_company.setProperty("role", "primary")
        self.gb29446_view_record = QPushButton("查看对标记录")
        self.gb29446_view_record.setProperty("role", "secondary")
        self.gb29446_view_record.setEnabled(False)
        self.gb29446_export_word = QPushButton("导出报告（Word）")
        self.gb29446_export_word.setObjectName("gb29446ExportWordButton")
        self.gb29446_export_word.setEnabled(False)
        self.gb29446_result_message = QLabel("尚未计算")
        self.gb29446_result_message.setWordWrap(True)
        self.gb29446_result_message.setTextFormat(Qt.TextFormat.RichText)
        self.coal_limits = QLabel()
        self.coal_limits.setWordWrap(True)
        gb29446_layout.addWidget(self.coal_limits)
        gb29446_layout.addWidget(self.gb29446_result_message)
        gb_result_section_layout.addWidget(self.gb29446_result_card)

        self.gb29446_explanation = QLabel("")
        self.gb29446_explanation.setWordWrap(True)
        # 说明里含 E_d / e_d 真下标（富文本）；只有显式声明富文本才会渲染为下标。
        self.gb29446_explanation.setTextFormat(Qt.TextFormat.RichText)
        self.gb29446_explanation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.gb29446_basis = QLabel("")
        self.gb29446_basis.setWordWrap(True)
        # 页面顶部已有统一的「查看标准原文」入口；这里不再重复一个同样的按钮，
        # 只保留本页特有的「统计范围说明」。
        self.gb29446_scope_toggle = QPushButton("展开统计范围说明")
        self.gb29446_scope_toggle.setCheckable(True)
        self.gb29446_scope_details = QLabel(STATISTICS_SCOPE)
        self.gb29446_scope_details.setWordWrap(True)
        self.gb29446_scope_details.setVisible(False)
        self.gb29446_scope_toggle.toggled.connect(
            lambda expanded: (
                self.gb29446_scope_details.setVisible(expanded),
                self.gb29446_scope_toggle.setText("收起统计范围说明" if expanded else "展开统计范围说明"),
            )
        )
        gb_form.addRow(self.gb29446_scope_toggle)
        gb_form.addRow(self.gb29446_scope_details)
        self.gb29446_details_toggle = QPushButton("展开计算过程与条款依据")
        self.gb29446_details_toggle.setCheckable(True)
        self.gb29446_details_toggle.hide()
        self.gb29446_details_toggle.toggled.connect(self.toggle_result_details)
        self.gb29446_precision = QLabel()
        self.gb29446_precision.setWordWrap(True)
        gb29446_layout.addWidget(self.gb29446_precision)
        gb29446_layout.addWidget(self.gb29446_details_toggle)
        gb29446_layout.addWidget(self.gb29446_explanation)
        gb29446_layout.addWidget(self.gb29446_basis)
        result_actions = QHBoxLayout()
        result_actions.addStretch()
        result_actions.addWidget(self.gb29446_view_record)
        result_actions.addWidget(self.gb29446_export_word)
        result_actions.addWidget(self.gb29446_next_company)
        gb29446_layout.addLayout(result_actions)
        self.gb29446_result_card.setStyleSheet("QFrame#card, QWidget#coreMetric, QWidget#coreMetrics { background: transparent; border: none; }")


GB29446_COAL_TYPE_KEY = "coal_type"

#: 选煤电力单耗指标中按选煤工艺查附录A的展示计算 key。
GB29446_PROCESS_FACTOR_KEY = "process_factor"

def _gb29446_product_has_process_factor_rows(product) -> bool:
    """该煤种是否存在可用的“选煤工艺 → 折算系数 k”查表行。

    判定条件与选择器读取系数时的条件完全一致：``process_factor`` 的 lookup
    公式中至少有一行按 ``washing_process`` 相等匹配到常量系数。只要一行都取
    不到，工艺下拉框就是空的，规则即视为不完整。
    """

    for indicator in product.indicators:
        for display in indicator.display_calculations:
            if display.key != GB29446_PROCESS_FACTOR_KEY or display.formula.op != "lookup":
                continue
            for row in display.formula.rows:
                condition = row.condition
                expression = row.expression
                if (
                    condition.op == "eq"
                    and condition.field == "washing_process"
                    and expression.op == "constant"
                    and condition.value is not None
                    and expression.value is not None
                ):
                    return True
    return False


def gb29446_rule_is_compatible(definition) -> bool:
    """判断已加载的 GB 29446 定义是否具备正式 r2 规则所需的结构。

    返回 ``True`` 仅当**全部**满足：

    1. ``selection_schema`` 中含 ``coal_type`` 层级；
    2. 每个煤种都有非空的 ``selection_values["coal_type"]``；
    3. 每个煤种的选煤电力单耗指标都有可用的 ``process_factor`` 查表行。

    ``None`` 或空定义返回 ``False``。本函数是纯判定，不做任何业务计算。
    """

    if definition is None:
        return False
    if not any(level.key == GB29446_COAL_TYPE_KEY for level in definition.selection_schema):
        return False
    if not definition.products:
        return False
    for product in definition.products:
        coal_type = product.selection_values.get(GB29446_COAL_TYPE_KEY)
        if coal_type is None or not str(coal_type).strip():
            return False
        if not _gb29446_product_has_process_factor_rows(product):
            return False
    return True


def grade_basis(item: IndicatorResult) -> str:
    lines = []
    for reference in item.source_references:
        clause = (reference.clause or "").split(" ", 1)[0]
        if clause in {"3.1", "3.2"} and reference.table:
            lines.append(f"等级依据：第{clause}条，{reference.table}")
        elif clause == "5.2" and reference.table:
            lines.append(f"计算依据：第{clause}条，{reference.table}")
        elif clause == "附录A" and reference.table:
            lines.append(f"折算系数依据：{clause}{reference.table}")
    return "\n".join(lines)


def warning_for_display(
    request: EvaluationRequest, warning: str, standard: StandardDefinition | None,
) -> str:
    product = next(
        (
            item
            for item in (standard.products if standard else [])
            if item.id == request.product_id
        ),
        None,
    )
    return render_gb29446_warning(warning, standard, product) if standard is not None and product is not None else warning


class CoalEditor(CoalWidgets, EvaluationEditor):
    repeat_after_save = True
    refresh_readiness_on_input = False
    calculate_label_after_save = "重新计算并生成新记录"

    def __init__(self):
        CoalWidgets.__init__(self)
        EvaluationEditor.__init__(self)
        self.gb29446_next_company.clicked.connect(self.start_next_company)
        self.form = self.gb29446_form_container
        self.year_input = self.gb29446_year
        self.result_section = self.gb29446_result_section
        self.view_record = self.gb29446_view_record
        self.export_word = self.gb29446_export_word
        self.current_standard = None
        self._result_invalidated = False
        for field in (self.gb29446_organization, self.gb29446_year, self.gb29446_custom_period, self.gb29446_electricity,
                      self.gb29446_raw_coal, self.gb29446_notes):
            field.textChanged.connect(self._emit_changed)
        self.gb29446_period.currentIndexChanged.connect(self._gb29446_period_changed)
        self.gb29446_period.currentIndexChanged.connect(self._emit_changed)
        self.gb29446_coal_type.currentIndexChanged.connect(self._gb29446_coal_changed)
        self.gb29446_coal_type.currentIndexChanged.connect(self._sync_coal_radios)
        self.gb29446_coal_type.currentIndexChanged.connect(self._emit_changed)
        self.gb29446_process.currentIndexChanged.connect(self._gb29446_process_changed)
        self.gb29446_process.currentIndexChanged.connect(self._emit_changed)

    def toggle_result_details(self, expanded):
        self.gb29446_explanation.setVisible(expanded)
        self.gb29446_basis.setVisible(expanded)
        self.gb29446_details_toggle.setText("收起计算过程与条款依据" if expanded else "展开计算过程与条款依据")

    def start_next_company(self):
        if self.saved_id is None:
            return
        for field in (self.gb29446_organization, self.gb29446_electricity,
                      self.gb29446_raw_coal, self.gb29446_notes):
            field.clear()
        self.activate(self.current_standard)
        self.gb29446_organization.setFocus()
        self.scroll.ensureWidgetVisible(self.gb29446_organization)

    def _emit_changed(self, *_args):
        self.form.changed.emit()

    def activate(self, standard):
        self.current_standard = standard
        self._apply_gb29446_rule_compatibility()
        if self.gb29446_rule_compatible:
            self._populate_gb29446_coal_types()
        self._refresh_gb29446_processes(self._selected_product())
        self.clear_result()
        if not self.gb29446_rule_compatible:
            self.gb29446_result_message.setText(GB29446_RULE_INCOMPATIBLE_MESSAGE)
        return self.selected_product_id()

    def check_ready(self, standard):
        return gb29446_rule_is_compatible(standard)

    def selected_product_id(self):
        return self.gb29446_coal_type.currentData()

    def _selected_product(self):
        return next((item for item in (self.current_standard.products if self.current_standard else ())
                     if item.id == self.selected_product_id()), None)

    def select_product(self, product_id):
        index = self.gb29446_coal_type.findData(product_id)
        if index >= 0:
            self.gb29446_coal_type.setCurrentIndex(index)

    def invalidate(self):
        self.gb29446_next_company.hide()
        had_result = self.saved_id is not None or self._result_invalidated
        self.clear_result()
        if had_result:
            self._result_invalidated = True
            self.gb29446_result_message.setText(self.stale_notice)
        return self.selected_product_id()

    def load_request(self, request):
        coal_index = self.gb29446_coal_type.findData(request.product_id)
        if coal_index >= 0:
            self.gb29446_coal_type.setCurrentIndex(coal_index)
        self.gb29446_organization.setText(request.organization_name or "")
        self.gb29446_year.setText(period_year(request.notes))
        period, custom_period, note = decode_period_notes(request.notes)
        period_index = self.gb29446_period.findData(period)
        if period_index >= 0:
            self.gb29446_period.setCurrentIndex(period_index)
        self.gb29446_custom_period.setText(custom_period)
        self.gb29446_custom_period.setVisible(period == "自定义")
        self.gb29446_notes.setText(note)
        supplied_process = request.inputs.get("washing_process")
        if supplied_process is not None:
            process_index = self.gb29446_process.findData(str(supplied_process.value))
            if process_index >= 0:
                self.gb29446_process.setCurrentIndex(process_index)
        supplied_electricity = request.inputs.get("electricity_consumption")
        self.gb29446_electricity.setText(
            str(supplied_electricity.value) if supplied_electricity is not None else ""
        )
        supplied_raw_coal = request.inputs.get("raw_coal_input")
        self.gb29446_raw_coal.setText(
            str(supplied_raw_coal.value) if supplied_raw_coal is not None else ""
        )

    def _apply_gb29446_rule_compatibility(self) -> None:
        """按当前 GB 29446 规则是否兼容，显示/隐藏选择器与提示。

        不兼容时：显示中文提示、隐藏煤种与选煤工艺选择器（以及自动匹配的折算系数）、
        清空选择并禁用正式计算按钮；兼容时恢复原样。正常 r2 路径行为不变。
        """

        incompatible = not gb29446_rule_is_compatible(self.current_standard)
        self.gb29446_rule_compatible = not incompatible
        message = getattr(self, "gb29446_incompatibility_message", None)
        if message is not None:
            message.setVisible(incompatible)
        form = getattr(self, "gb29446_form_layout", None)
        if form is not None:
            if self.current_standard and self.current_standard.products:
                product = self.current_standard.products[0]
                labels = gb29446_business_labels(self.current_standard, product)
                for widget, key, suffix in (
                    (self.gb29446_coal_type, "coal_type", ""),
                    (self.gb29446_process, "washing_process", ""),
                    (self.gb29446_electricity, "electricity_consumption", "（kW·h）"),
                    (self.gb29446_raw_coal, "raw_coal_input", "（t）"),
                    (self.gb29446_factor, "process_factor", "（自动匹配，只读）"),
                ):
                    field_widget = widget.feedback_widget if isinstance(widget, DecimalField) else widget
                    label_widget = self.gb29446_business_fields.labels.get(field_widget)
                    if isinstance(label_widget, QLabel):
                        label_widget.setText(_rich_text(labels[key] + suffix + (" · 来源：附录A 表A.1" if key == "process_factor" else "")))
                        if isinstance(widget, DecimalField):
                            widget.setAccessibleName(labels[key])
                            widget.refresh_feedback()
            self.gb29446_coal_buttons.setEnabled(not incompatible)
            for widget in (self.gb29446_coal_buttons, self.gb29446_process, self.gb29446_factor):
                self.gb29446_business_fields.labels[widget].parentWidget().setVisible(not incompatible)
        for widget in (self.gb29446_coal_type, self.gb29446_process, self.gb29446_factor):
            widget.setEnabled(not incompatible)
        if incompatible:
            for combo in (self.gb29446_coal_type, self.gb29446_process):
                combo.blockSignals(True)
                combo.clear()
                combo.blockSignals(False)
            self.gb29446_factor.setText("")
            self.gb29446_result_message.setText(GB29446_RULE_INCOMPATIBLE_MESSAGE)


    @staticmethod
    def _gb29446_factor_map(product) -> dict[str, Decimal]:
        """Read the Appendix A lookup from the rule definition for the selector."""
        factors: dict[str, Decimal] = {}
        for indicator in product.indicators:
            for display in indicator.display_calculations:
                if display.key != "process_factor" or display.formula.op != "lookup":
                    continue
                for row in display.formula.rows:
                    condition = row.condition
                    expression = row.expression
                    if (
                        condition.op == "eq"
                        and condition.field == "washing_process"
                        and expression.op == "constant"
                        and condition.value is not None
                        and expression.value is not None
                    ):
                        factors[str(condition.value)] = Decimal(str(expression.value))
        return factors

    def _populate_gb29446_coal_types(self) -> None:
        combo = self.gb29446_coal_type
        previous = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        if self.current_standard is not None:
            seen: set[str] = set()
            for product in self.current_standard.products:
                # 只使用规则声明的煤种；绝不使用 product.name 冒充煤种。
                coal_type = str(product.selection_values.get(GB29446_COAL_TYPE_KEY) or "").strip()
                if coal_type and coal_type not in seen:
                    combo.addItem(coal_type, product.id)
                    seen.add(coal_type)
        restored = combo.findText(previous) if previous else -1
        combo.setCurrentIndex(restored)
        combo.blockSignals(False)
        self._sync_coal_radios()

    def _refresh_gb29446_processes(self, product=None) -> None:
        combo = self.gb29446_process
        previous = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        factors = self._gb29446_factor_map(product) if product is not None else {}
        process_definition = next(
            (item for item in product.input_definitions if item.key == "washing_process"),
            None,
        ) if product is not None else None
        choices = (
            [choice for choice in process_definition.choices if choice in factors]
            if process_definition is not None and process_definition.choices
            else list(factors)
        )
        combo.addItem("请选择选煤工艺类型", None)
        for choice in choices:
            combo.addItem(choice, choice)
        restored = combo.findData(previous) if previous else -1
        if restored >= 0:
            combo.setCurrentIndex(restored)
        combo.blockSignals(False)
        self._update_gb29446_factor(factors)

    def _update_gb29446_factor(self, factors: dict[str, Decimal] | None = None) -> None:
        product = self._selected_product()
        factors = factors if factors is not None else self._gb29446_factor_map(product) if product else {}
        process = self.gb29446_process.currentData()
        factor = factors.get(str(process)) if process else None
        self.gb29446_factor.setText(format(factor, "f") if factor is not None else "")

    def _gb29446_coal_changed(self, _index: int = 0) -> None:
        self._refresh_gb29446_processes(self._selected_product())

    def _sync_coal_radios(self, *_args) -> None:
        text = self.gb29446_coal_type.currentText()
        self.coal_button_group.setExclusive(False)
        for button in self.coal_button_group.buttons():
            button.setChecked(button.text() == text)
        self.coal_button_group.setExclusive(True)

    def _gb29446_process_changed(self, _index: int = 0) -> None:
        self._update_gb29446_factor()

    def _gb29446_period_changed(self, _index: int = 0) -> None:
        is_custom = self.gb29446_period.currentData() == "自定义"
        self.gb29446_custom_period.setVisible(is_custom)

    def clear_result(self) -> None:
        self.coal_limits.clear()

        self.gb29446_next_company.hide()
        self.gb29446_precision.clear()
        self.gb29446_precision.hide()
        self.gb29446_details_toggle.setChecked(False)
        self.gb29446_details_toggle.hide()
        self._result_invalidated = False
        self.gb29446_field_error.clear()
        self.set_saved()
        self.gb29446_metrics.hide()
        self.gb29446_result_ed.setText("— kW·h/t")
        self.gb29446_result_grade.setText("—")
        has_quantities = all(field.text().strip() for field in
                             (self.gb29446_electricity, self.gb29446_raw_coal))
        self.gb29446_result_message.setText(
            "电量与原煤量已录入，等待计算。" if has_quantities else "请录入选煤用电量和入选原煤量。"
        )
        self.gb29446_explanation.clear()
        self.gb29446_basis.clear()
        self.gb29446_explanation.hide()
        self.gb29446_basis.hide()

    def _gb29446_quantity_input(self, product, key: str, field: QLineEdit) -> InputValue:
        """校验并包装 GB 29446 标准公式必须的一个数量输入（MUST BLOCK / WARN ONLY）。

        标签与单位都取自规则定义本身，界面不写死业务文字。必须**当场阻止**、且不生成
        任何评价记录的三类情况（对应 §五 的分类）：

        * 空值——标准公式 ``e_d = E_d × k ÷ m`` 需要该数据，``m`` 还是分母；
        * 非数字或非有限值——公式根本无法代入；
        * 小于或等于 0——``m`` 为 0 即除零；``E_d`` 的领域守卫同样要求大于 0
          （``EvaluationEngine._validate_inputs``），界面只做前置拦截，不重算任何东西。

        仍可录入标准允许的有限值，超长数量在保存前另行核对。
        """

        definition = next((item for item in product.input_definitions if item.key == key), None)
        if definition is None:
            # 这两个数量由**指标**声明（产品只声明煤种/工艺等选择项），查找方式与引擎一致。
            definition = next(
                (
                    item
                    for indicator in product.indicators
                    for item in indicator.input_definitions
                    if item.key == key
                ),
                None,
            )
        label = definition.label if definition is not None else key
        raw = field.text().strip()
        if not raw:
            raise ValueError(f"{label} 不能为空。")
        try:
            value = parse_decimal(raw, field_name=label)
        except ValueError as exc:
            # 领域解析器的中文提示直接复用，避免界面出现第二套数值口径。
            raise ValueError(f"{exc}。") from exc
        if value <= 0:
            raise ValueError(f"{label} 必须大于 0（软件防误录校验）。")
        # 保留用户录入的原始十进制字面量：Numeric full-value 语义不得被界面改写。
        return InputValue(value=raw, unit=definition.unit if definition is not None else None)

    def collect_request(self, selection_mode) -> EvaluationRequest:
        assert self.current_standard is not None
        organization = self.gb29446_organization.text().strip()
        if not organization:
            raise ValueError("请填写企业名称。")
        year = self.gb29446_year.text().strip()
        if not valid_period_year(year):
            raise ValueError("请填写四位统计年度。")
        period = str(self.gb29446_period.currentData() or "全年")
        custom_period = self.gb29446_custom_period.text().strip()
        if period == "自定义" and not custom_period:
            raise ValueError(f"请填写自定义{PERIOD_LABEL}。")
        product_id = self.gb29446_coal_type.currentData()
        if not product_id:
            raise ValueError("请选择选煤企业类型。")
        product = next(
            (item for item in self.current_standard.products if item.id == product_id),
            None,
        )
        if product is None:
            raise ValueError("所选选煤企业类型没有对应的标准评价规则。")
        process = self.gb29446_process.currentData()
        if not process:
            raise ValueError("请选择选煤工艺类型。")
        inputs = {"washing_process": InputValue(value=str(process))}
        # 标准公式 e_d = E_d × k ÷ m 的两个必填量：空值 / 非数字 / 不大于 0 必须在这里
        # 就被拒绝（MUST BLOCK），不能先生成一条“不完整”记录再让用户去结果页里找原因。
        for key, field in (
            ("electricity_consumption", self.gb29446_electricity),
            ("raw_coal_input", self.gb29446_raw_coal),
        ):
            inputs[key] = self._gb29446_quantity_input(product, key, field)
        notes = encode_period_notes(period, custom_period, self.gb29446_notes.text(), year=year)
        return EvaluationRequest(
            evaluation_date=date.today(),
            standard_id=self.current_standard.id,
            product_id=product.id,
            selection_mode=selection_mode,
            input_mode=InputMode.DETAIL,
            inputs=inputs,
            organization_name=organization,
            notes=notes,
        )

    def show_result(self, application, request: EvaluationRequest, result: EvaluationResult) -> bool:
        item = next(
            (
                row
                for row in result.results
                if row.indicator_id in {"GB_29446-2019.coking-coal", "GB_29446-2019.power-coal"}
            ),
            result.results[0] if result.results else None,
        )
        if item is None:
            self.gb29446_metrics.hide()
            return False

        self.gb29446_basis.setText(grade_basis(item))
        if item.actual_value is None:
            self.gb29446_result_ed.setText("— kW·h/t")
            self.gb29446_result_grade.setText("—")
            self.gb29446_result_message.setText(
                _rich_text(
                    "无法计算："
                    + "；".join(
                        warning_for_display(request, warning, self.current_standard) for warning in item.warnings
                    )
                )
            )
            self.gb29446_explanation.setText("请根据提示补全或修正评价数据后重新计算。")
            self.gb29446_explanation.show()
            self.gb29446_export_word.setEnabled(False)
            return True

        try:
            if self.saved_id == result.evaluation_id:
                view = application.get_report_view(result.evaluation_id)
            else:
                if self.current_standard is None:
                    raise ValueError("缺少预览所用规则。")
                view = build_report_view(request, result, self.current_standard)
        except Exception:
            _LOGGER.exception("选煤结果共享视图生成失败：%s", result.evaluation_id)
            self.gb29446_export_word.setEnabled(False)
            self.gb29446_result_message.setText("结果暂未显示，请查看对标记录。" if self.saved_id else "预览结果暂未显示。")
            return False
        self.gb29446_result_ed.setText(f"{view.actual.value} {view.actual.unit}")
        limits = "　·　".join(f"{t.label} {t.value}" for t in view.thresholds)
        self.coal_limits.setText(f"{limits} {view.actual.unit}" + (f"\n{view.gap}" if view.gap else ""))
        self.gb29446_metrics.show()
        self.gb29446_next_company.setVisible(self.saved_id is not None)
        self.gb29446_result_grade.setText(view.grade.value)
        self.gb29446_result_grade.setStyleSheet(f"color: {RESULT_INK[result_tone(view.grade.value)]};")
        self.gb29446_result_message.setText("已生成对标记录。" if self.saved_id else "尚未实施标准预览，未生成对标记录。")
        check = quantity_check(item.actual_value, item.corrected_thresholds.values(), item.unit, COAL_CHECK)
        limit_band = "　｜　".join(f"{field.label.removesuffix('上限')} ≤ {field.value}" for field in view.thresholds)
        self.gb29446_precision.setText(
            f"{request.organization_name or '未填写企业名称'}　·　判级采用完整值 {view.actual_full_value} {item.unit}\n"
            f"{limit_band} {item.unit}\n{view.comparison}　{view.basis[0] if view.basis else ''}")
        self.gb29446_precision.setTextFormat(Qt.TextFormat.PlainText)
        self.gb29446_precision.show()
        self.gb29446_explanation.setText(_rich_text("\n".join(filter(None, (check, *view.explanation, *view.warnings)))))
        self.gb29446_details_toggle.show()
        self.gb29446_details_toggle.setChecked(bool(check or view.warnings))
        self.toggle_result_details(self.gb29446_details_toggle.isChecked())
        self.gb29446_basis.setText("\n".join(view.basis))
        self.gb29446_scope_details.setText(view.scope.value)
        return True

    def _scroll_to_gb29446_result(self) -> None:
        content = self.scroll.widget()
        content.layout().activate()
        heading_y = self.gb29446_result_heading.mapTo(content, self.gb29446_result_heading.rect().topLeft()).y()
        self.scroll.verticalScrollBar().setValue(max(0, heading_y - 18))

    def _incompatibility_reason(self, application, standard):
        if standard is None or standard.id != GB29446_STANDARD_ID:
            try:
                standard = (application.get_published_standard(GB29446_STANDARD_ID)
                            or application.get_standard(GB29446_STANDARD_ID))
            except Exception:
                return None
        if standard is not None and not self.check_ready(standard):
            return GB29446_RULE_INCOMPATIBLE_MESSAGE
        return None

    def calculate(self, application, standard, selection_mode, request):
        parent = self.form.window()
        if self.saved_id and QMessageBox.question(
            parent, "再次计算", "重新计算将另存为一条对标记录。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return None
        self.clear_result()
        reason = self._incompatibility_reason(application, standard)
        if reason is not None:
            self.gb29446_result_message.setText(reason)
            self.gb29446_explanation.setText("当前标准规则无法用于正式评价，未生成对标记录。")
            QMessageBox.warning(parent, "标准规则不兼容", reason)
            return None
        try:
            request = request or self.collect_request(selection_mode)
        except ValueError as exc:
            message = str(exc) if type(exc) is ValueError else "评价信息未通过校验，请检查统计期、选煤企业类型、选煤工艺类型及输入数据。"
            self.gb29446_result_message.setText(_rich_text(message))
            self.gb29446_field_error.setText(message)
            target = (self.gb29446_organization if "企业名称" in message else
                      self.coal_button_group.buttons()[0] if "选煤企业类型" in message else
                      self.gb29446_year if "统计年度" in message else
                      self.gb29446_electricity if "电力" in message else
                      self.gb29446_raw_coal if "原煤" in message else
                      self.gb29446_custom_period if "统计期" in message else self.gb29446_process)
            target.setFocus()
            self.scroll.ensureWidgetVisible(target)
            self.gb29446_explanation.setText("请根据提示修正评价数据后重新计算。")
            QMessageBox.warning(parent, "评价信息未通过校验", message)
            return None
        is_preview = request.selection_mode is StandardSelectionMode.FUTURE
        try:
            if not is_preview and not self._confirm_long_quantities(request):
                self.gb29446_result_message.setText("已取消生成对标记录，请核对数量和单位。")
                return None
            result = application.preview_evaluation(request) if is_preview else application.evaluate(request)
        except Exception as exc:
            if type(exc) is ValueError:
                self.gb29446_result_message.setText(_rich_text(f"无法计算：{exc}"))
                self.gb29446_explanation.setText("请根据提示修正评价数据后重新计算。")
                QMessageBox.warning(parent, "无法计算", str(exc))
            else:
                message = "计算未完成，请检查输入数据、单位和选煤工艺类型后重试。"
                self.gb29446_result_message.setText(message)
                QMessageBox.critical(parent, "无法计算", message)
            return None
        self.set_saved(None if is_preview else result.evaluation_id)
        try:
            display_ok = self.show_result(application, request, result)
        except Exception:
            _LOGGER.exception("记录保存后的结果展示失败")
            display_ok = False
        if not display_ok:
            self.export_word.setEnabled(False)
            self.gb29446_result_message.setText(
                "记录已保存，结果暂未显示，请查看对标记录。" if self.saved_id else "预览结果暂未显示。"
            )
            QMessageBox.warning(
                parent, "结果展示未完成",
                "对标记录已保存，请在「对标记录」中查看结果。"
                if not is_preview else "预览结果展示未完成，请重试。",
            )
            return None
        if any(item.grade is Grade.INCOMPLETE for item in result.results):
            QMessageBox.warning(parent, "无法计算", "输入数据未通过校验，未生成电耗等级。请查看评价结果中的提示并修正。")
            return None
        QTimer.singleShot(0, self._scroll_to_gb29446_result)
        return None

    def _confirm_long_quantities(self, request: EvaluationRequest) -> bool:
        # 科学计数法本身仍是合法数值。这里只检查无法按普通表单宽度读清的数量。
        suspicious = []
        for key, label in (("electricity_consumption", "选煤电力消耗量"),
                           ("raw_coal_input", "入选原煤量")):
            supplied = request.inputs.get(key)
            if supplied is None:
                continue
            value = parse_decimal(supplied.value, field_name=label)
            if not value.is_zero() and abs(value.adjusted()) >= 15:
                suspicious.append(f"{label} {value:.6E} {supplied.unit or ''}".strip())
        if not suspicious:
            return True
        return QMessageBox.question(
            self.form.window(), "核对录入数量",
            "\n".join(suspicious) + "\n请核对数量和单位。按当前录入值计算并生成记录？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Yes


def coal_requirements(standard):
    rows = []
    references = []
    for product in standard.products:
        for indicator in product.indicators:
            base = indicator.base_thresholds or indicator.thresholds
            limits = tuple("—" if exp is None else exp.value if exp.op == "constant" else "公式/条件"
                           for exp in (base.level_1, base.level_2, base.level_3))
            name = product.selection_values.get(GB29446_COAL_TYPE_KEY, product.name)
            rows.append((name, indicator.name, indicator.unit, *limits))
            references.extend(f"{name}：{line}" for line in grade_basis(indicator).splitlines() if line.startswith("等级依据："))
    return StandardRequirements("选煤电力单耗三级上限如下。统计范围：" + STATISTICS_SCOPE,
                                "选煤企业类型", tuple(rows), tuple(dict.fromkeys(references)))


def coal_history_html(loaded, view):
    if view is None:
        return snapshot_history_html(
            loaded, labels_for=gb29446_business_labels,
            input_keys={"washing_process", "electricity_consumption", "raw_coal_input"},
            warning_for=render_gb29446_warning,
        )

    request, result, _ = loaded
    basic = history_basics(request, result)
    grade_basis = [view.comparison, *(f"{f.label}：{f.value} {f.unit}" for f in view.thresholds), *view.explanation, *view.warnings]
    if view.gap:
        grade_basis.append(view.gap)
    fields = (view.enterprise_type, view.process_type, view.electricity, view.raw_coal, view.factor)
    inputs = [f"{f.label}：{f.value} {f.unit}" for f in fields if f is not None]
    explanation = [*view.explanation, *view.basis, f"{view.scope.label}：{view.scope.value}", *view.warnings]
    if "原结果未重新计算" in view.mapping_adoption:
        explanation.append(view.mapping_adoption)

    lead = '<table width="100%" cellpadding="8"><tr><td>选煤电力单耗</td><td>评价结果</td></tr><tr>'
    lead += (
        f'<td style="font-size:26px; color:#18364F;">{escape(view.actual.value)} {escape(view.actual.unit)}</td>'
        f'<td style="font-size:26px; color:{RESULT_INK[result_tone(view.grade.value)]};">{escape(view.grade.value)}</td></tr></table>'
    )
    return (
        lead + section("基本信息", basic) + section("等级上限与判级依据", grade_basis),
        section("输入数据", inputs) + section("计算与依据", explanation),
    )


DESKTOP_ADAPTER = DesktopStandardAdapter(
    editor=CoalEditor,
    requirements=coal_requirements,
    scope_text="适用于煤炭行业煤炭洗选过程选煤电力单耗的计算、考核，以及新建和改扩建企业的电力单耗控制。",
    report_filename="选煤电力单耗等级评价报告.docx",
    history_snapshot_html=coal_history_html,
    primary_evaluation=True,
)
