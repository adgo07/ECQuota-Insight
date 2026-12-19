"""独立历史只读页：仅消费保存的三件快照及报告视图。"""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QIcon
from pathlib import Path
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget, QTextEdit
from uebench.application.reporting import GRADE_SCOPE
from .record_presentation import snapshot_history_html
from .standard_ui import standard_adapter
from uebench.application.official_sources import (
    NO_OFFICIAL_SOURCE_LABEL, VIEW_OFFICIAL_SOURCE_BUTTON_TEXT, official_source_platform_name, official_source_url,
)


from .responsive_page import ResponsivePage


class RecordDetailPage(ResponsivePage):
    back_requested = Signal()
    export_requested = Signal(str)
    source_requested = Signal(str)

    def __init__(self, *, back_label="返回对标记录"):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.record_id = None
        self.standard_id = None
        body = QVBoxLayout(self)
        body.setContentsMargins(24, 20, 24, 20)
        self.back = back = QPushButton(back_label)
        back.setIcon(QIcon(str(Path(__file__).resolve().parents[1] / "resources/icons/back.svg")))
        back.setIconSize(QSize(18, 18))
        back.clicked.connect(self.back_requested)
        body.addWidget(back, 0, Qt.AlignLeft)
        self.title = QLabel("对标记录详情")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setProperty("class", "pageTitle")
        body.addWidget(self.title)
        actions = QHBoxLayout()
        actions.addStretch()
        self.source_button = QPushButton(VIEW_OFFICIAL_SOURCE_BUTTON_TEXT)
        self.source_button.setObjectName("recordOfficialSourceButton")
        self.source_button.clicked.connect(lambda: self.source_requested.emit(self.standard_id))
        self.export_button = QPushButton("导出报告（Word）")
        self.export_button.setObjectName("recordExportWordButton")
        self.export_button.setProperty("role", "primary")
        self.export_button.clicked.connect(lambda: self.export_requested.emit(self.record_id))
        actions.addWidget(self.source_button)
        actions.addWidget(self.export_button)
        body.addLayout(actions)
        self.notice = QLabel("")
        self.notice.setWordWrap(True)
        body.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.result_content = QTextEdit()
        self.result_content.setObjectName("record_detail_content")
        self.input_content = QTextEdit()
        self.input_content.setObjectName("record_detail_inputs")
        self.result_content.setAccessibleName("保存的基本信息与结果")
        self.input_content.setAccessibleName("保存的输入数据与计算依据")
        for text in (self.result_content, self.input_content):
            text.setReadOnly(True)
            text.document().setDocumentMargin(20)
        self.tabs.addTab(self.result_content, "基本信息与结果")
        self.tabs.addTab(self.input_content, "输入数据与计算依据")
        body.addWidget(self.tabs, 1)

    def show_error(self, record_id, message):
        self.record_id = record_id
        self.standard_id = None
        self.title.setText("对标记录详情")
        self.notice.setText(message)
        self.notice.hide()
        self.export_button.setEnabled(False)
        self.export_button.setToolTip("")
        self.source_button.setEnabled(False)
        self.source_button.setToolTip("")
        self.result_content.setPlainText(message)
        self.input_content.clear()
        self.tabs.setCurrentIndex(0)

    def show_record(self, loaded, view, export_reason):
        request, result, snapshot = loaded
        self.record_id = result.evaluation_id
        self.standard_id = result.standard_id
        self.title.setText(request.organization_name or "对标记录详情")
        self.export_button.setEnabled(view is not None)
        self.export_button.setToolTip(export_reason or "使用该记录保存时的数据生成报告")
        source = official_source_url(result.standard_id)
        self.source_button.setEnabled(bool(source))
        self.source_button.setToolTip(official_source_platform_name(source) if source else NO_OFFICIAL_SOURCE_LABEL)
        notices = ["这是保存时结果。" + GRADE_SCOPE]
        if export_reason:
            notices.append(f"无法导出 Word 报告。{export_reason}")
        if not source:
            notices.append(f"{NO_OFFICIAL_SOURCE_LABEL}。")
        self.notice.setText("\n".join(notices))
        self.notice.setVisible(bool(notices))
        adapter = standard_adapter(result.standard_id)
        rendered = adapter.history_html(view) if adapter and adapter.history_html else None
        if rendered is None:
            rendered = (adapter.history_snapshot_html(loaded, view)
                        if adapter and adapter.history_snapshot_html else snapshot_history_html(loaded))
        results_html, inputs_html = rendered
        self.result_content.setHtml(results_html)
        self.input_content.setHtml(inputs_html)
        self.tabs.setCurrentIndex(0)
        for text in (self.result_content, self.input_content):
            text.verticalScrollBar().setValue(0)
