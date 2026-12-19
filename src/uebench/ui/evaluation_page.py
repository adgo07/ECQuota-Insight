from __future__ import annotations

from uuid import uuid4

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from uebench.application.evaluation_support import FORMAL_EVALUATION_UNSUPPORTED_LABEL
from uebench.application.official_sources import (
    NO_OFFICIAL_SOURCE_LABEL,
    VIEW_OFFICIAL_SOURCE_BUTTON_TEXT,
)
from uebench.domain.models import InputMode, SelectionLevel
from .page_widgets import append_table_row, configure_table, create_card, setup_page_layout
from .responsive_page import ResponsivePage
from .standard_editors import EvaluationEditor


class EvaluationPage(ResponsivePage):
    """正式对标页面及其专用和通用录入控件。"""

    def __init__(self, editors: dict[str, EvaluationEditor]) -> None:
        super().__init__()
        page_layout = setup_page_layout(self, "新建对标")
        self.eval_standard_summary = QLabel("")
        self.eval_standard_summary.setWordWrap(True)
        self.eval_standard_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        page_layout.addWidget(self.eval_standard_summary)
        # 页面右上角：当前标准的软件评价支持状态 + 官方来源入口。两个入口都只使用
        # 已登记的官方来源服务，不在页面里硬编码任何地址。
        header = QHBoxLayout()
        self.eval_support_label = QLabel(FORMAL_EVALUATION_UNSUPPORTED_LABEL)
        self.eval_support_label.setObjectName("evaluationSupportStatus")
        self.eval_official_status = QLabel(NO_OFFICIAL_SOURCE_LABEL)
        self.eval_official_status.setObjectName("evaluationOfficialSourceStatus")
        self.eval_standard_open = QPushButton(VIEW_OFFICIAL_SOURCE_BUTTON_TEXT)
        self.eval_standard_open.setObjectName("evaluationOfficialSourceButton")
        header.addWidget(self.eval_support_label)
        header.addStretch()
        header.addWidget(self.eval_official_status)
        header.addWidget(self.eval_standard_open)
        page_layout.addLayout(header)
        self.evaluation_readiness_notice = QLabel("")
        self.evaluation_readiness_notice.setObjectName("evaluationReadinessNotice")
        self.evaluation_readiness_notice.setWordWrap(True)
        self.evaluation_readiness_notice.setStyleSheet("color: #B9484A; font-weight: bold;")
        self.evaluation_readiness_notice.setVisible(False)
        page_layout.addWidget(self.evaluation_readiness_notice)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(14)
        scroll.setWidget(content)
        page_layout.addWidget(scroll, 1)

        form_card, form_layout = create_card()
        # ECQ-RS05 M2 §四：普通用户不再选择“当前 / 历史 / 未来”版本范围。
        # 0.2.0 只有正式支持的当前标准，新建评价只列出正式可评价的标准；
        # “评价记录”里的历史记录查看不受影响（它读的是已保存的请求与结果快照）。
        self.eval_standard = QComboBox()
        self.eval_standard.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.eval_standard.setAccessibleName("对标标准")
        self.eval_standard.setPlaceholderText("选择对标标准")
        # 下拉框必须能完整显示“标准编号 + 标准名称”，否则用户无法确认自己选的是哪一项。
        self.eval_standard.setMinimumWidth(420)
        self.eval_standard.setMinimumContentsLength(34)
        self.eval_standard.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.eval_standard_choices = QWidget()
        self.eval_standard_choices.setAccessibleName("对标标准")
        self.eval_standard_choices_layout = QVBoxLayout(self.eval_standard_choices)
        self.eval_standard_choices_layout.setContentsMargins(0, 0, 0, 0)
        self.eval_standard_choice_group = QButtonGroup(self.eval_standard_choices)
        self.eval_standard_choice_group.idClicked.connect(self.eval_standard.setCurrentIndex)
        self.eval_standard_status = QLabel()
        self.eval_standard_status.setWordWrap(True)
        self.eval_standard_status.setMinimumWidth(250)
        page_layout.insertWidget(3, self.eval_standard_status)
        self.eval_product = QComboBox()
        self.eval_product.setVisible(False)
        self.selection_container = QWidget()
        self.selection_form = QFormLayout(self.selection_container)
        self.selection_form.setContentsMargins(0, 0, 0, 0)
        self.selection_form.setSpacing(6)
        self.selection_widgets: list[tuple[SelectionLevel, QComboBox]] = []
        self.eval_mode = QComboBox()
        self.eval_mode.addItem("直接录入实际值", InputMode.DIRECT.value)
        self.eval_mode.addItem("能源与产量明细计算", InputMode.DETAIL.value)
        # Kept as a hidden compatibility model field; the visible choice is
        # presented as two large checkable buttons beside the action buttons.
        self.eval_mode.setVisible(False)
        self.eval_date = QDateEdit(QDate.currentDate())
        self.eval_date.setCalendarPopup(False)
        self.eval_date.setReadOnly(True)
        self.eval_date.setEnabled(False)
        self.eval_date.setVisible(False)
        self.eval_organization = QLineEdit()
        self.eval_project = QLineEdit()
        self.eval_project.setVisible(False)
        self.eval_notes = QLineEdit()
        self.generic_form_container = QWidget()
        generic_form = QFormLayout(self.generic_form_container)
        generic_form.setContentsMargins(0, 0, 0, 0)
        generic_form.addRow("产品/工序", self.selection_container)
        generic_form.addRow("单位名称", self.eval_organization)

        # 「备注」不再出现在普通界面上；控件保留为不进入任何布局的内部承载，
        # 历史记录的 notes（核算周期 + 备注）才能继续原样载入与保存。
        self.eval_notes.setParent(self.generic_form_container)
        self.eval_notes.setVisible(False)

        page_layout.insertWidget(2, self.eval_standard)
        page_layout.insertWidget(2, self.eval_standard_choices)
        self.eval_standard.hide()
        self.eval_standard_choices.hide()
        form_layout.addWidget(self.generic_form_container)
        for editor in editors.values():
            editor.scroll = scroll
            form_layout.addWidget(editor.form)
        layout.addWidget(form_card)

        self.input_controls_container = QWidget()
        input_controls_layout = QVBoxLayout(self.input_controls_container)
        input_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.input_tabs = QTabWidget()
        self.eval_inputs = QTableWidget(0, 5)
        self.eval_inputs.setHorizontalHeaderLabels(["键", "名称", "值", "单位", "说明"])
        configure_table(self.eval_inputs, editable=True)
        self.energy_table = QTableWidget(0, 10)
        self.energy_table.setHorizontalHeaderLabels(["行ID", "能源名称", "分类键", "方向", "实物量", "单位", "折标系数", "系数单位", "分摊比例", "备注"])
        configure_table(self.energy_table, editable=True)
        self.production_table = QTableWidget(0, 8)
        self.production_table.setHorizontalHeaderLabels(["行ID", "产品名称", "分类键", "产量", "单位", "折算系数", "合格", "备注"])
        configure_table(self.production_table, editable=True)
        self.input_tabs.addTab(self.eval_inputs, "适用条件/修正参数")
        self.input_tabs.addTab(self.energy_table, "能源明细")
        self.input_tabs.addTab(self.production_table, "产量与分摊")
        self.input_tabs.setMinimumHeight(360)
        for table in (self.eval_inputs, self.energy_table, self.production_table):
            table.setMinimumHeight(300)
            table.verticalHeader().setDefaultSectionSize(48)
        input_hint = QLabel(
            "下方参数由所选标准和产品/工序自动生成。可直接点击“值”列输入；选择明细方式时，"
            "再填写能源明细和产量与分摊。"
        )
        self.input_hint = input_hint
        input_hint.setWordWrap(True)
        input_controls_layout.addWidget(input_hint)
        input_controls_layout.addWidget(self.input_tabs, 1)

        buttons = QHBoxLayout()
        mode_label = QLabel("输入方式")
        self.direct_mode_button = QPushButton("直接录入实际值")
        self.detail_mode_button = QPushButton("按能源/产量明细计算")
        for button in (self.direct_mode_button, self.detail_mode_button):
            button.setCheckable(True)
            button.setAutoExclusive(True)
        buttons.addWidget(mode_label)
        buttons.addWidget(self.direct_mode_button)
        buttons.addWidget(self.detail_mode_button)
        add_energy = QPushButton("新增能源行")
        add_energy.clicked.connect(lambda: append_table_row(self.energy_table, [str(uuid4())[:8], "", "", "input", "", "", "", "", "1", ""]))
        add_product = QPushButton("新增产量行")
        add_product.clicked.connect(lambda: append_table_row(self.production_table, [str(uuid4())[:8], "", "", "", "t", "1", "是", ""]))
        calculate = QPushButton("计算并判级")
        calculate.setProperty("role", "primary")
        self.calculate_button = calculate
        self.recalculate_menu = QMenu(calculate)
        buttons.addWidget(add_energy)
        buttons.addWidget(add_product)
        input_controls_layout.addLayout(buttons)
        layout.addWidget(self.input_controls_container)
        action_row = QHBoxLayout()
        self.calculation_save_notice = QLabel()
        self.calculation_save_notice.setWordWrap(True)
        action_row.addWidget(self.calculation_save_notice)
        action_row.addStretch()
        self.draft_button = QPushButton()
        self.draft_button.setToolTip("自动保留未完成的输入，点击继续录入草稿。草稿不参与判级。")
        action_row.addWidget(self.draft_button)
        action_row.addWidget(calculate)
        layout.addLayout(action_row)
        for editor in editors.values():
            if editor.result_section is not None:
                layout.addWidget(editor.result_section)

        self.generic_result_section, generic_result_layout = create_card()
        generic_result_layout.addWidget(QLabel("评价结果"))
        self.eval_results = QTableWidget(0, 14)
        self.eval_results.setHorizontalHeaderLabels(
            ["指标", "实际值", "单位", "1级基础", "2级基础", "3级基础", "1级修正", "2级修正", "3级修正", "判定", "警告", "依据页码", "条款/表号", "来源"]
        )
        configure_table(self.eval_results)
        self.eval_results.setMinimumHeight(220)
        self.eval_summary = QLabel("等级汇总：尚未计算")
        generic_result_layout.addWidget(self.eval_summary)
        generic_result_layout.addWidget(self.eval_results, 1)
        layout.addWidget(self.generic_result_section, 1)

        self.evaluation_scroll = scroll
        self.eval_standard.setEnabled(False)
