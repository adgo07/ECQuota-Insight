from __future__ import annotations

import logging
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile

from PySide6.QtCore import QSettings, QSignalBlocker, QSize, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QColor, QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from uebench import __version__
from uebench.application.desktop_services import DesktopServices
from uebench.application.backup_errors import BackupValidationError, RestoreSafetyError
from uebench.application.build_identity import (
    DiagnosticsFacts,
    load_build_identity,
    reconciliation_facts,
    render_diagnostics,
)
from uebench.application.evaluation_support import (
    FORMAL_EVALUATION_UNSUPPORTED_LABEL,
    standard_confirmation_message,
    supports_formal_evaluation,
)
from uebench.application.industry_benchmark import TRIAL_USE_NOTE, edition_replacement_notice
from uebench.application.benchmark_display import RESULT_INK, result_tone
from uebench.application.gb29446 import GB29446_STANDARD_ID
from uebench.application.official_sources import (
    NO_OFFICIAL_SOURCE_LABEL,
    OFFICIAL_SOURCE_PLATFORM_HOME,
    OFFICIAL_SOURCE_PLATFORM_NAME,
    VIEW_OFFICIAL_SOURCE_BUTTON_TEXT,
    official_source_platform_name,
    official_source_url,
)
from uebench.application.package_reconciliation import FORMAL_EVALUATION_INSTALLATION_MESSAGE
from uebench.application.trial_provenance import current_trial_build
from uebench.application.reporting import GRADE_SCOPE, coal_display_value, report_filename, report_number, saved_period
from uebench.application.search import standard_search_text
from uebench.bundled_resources import locate_user_manual
from uebench.domain.models import (
    EvaluationRequest,
    GRADE_LABELS,
    RECORD_CORRUPTED_LABEL,
    SelectionLevel,
    StandardSelectionMode,
    StandardDefinition,
    StorageCorruptionError,
)

from .brand import BrandLabel
from .form_drafts import FormDrafts
from .design_tokens import APP_STYLE
from .evaluation_controller import EvaluationController, NO_FORMAL_STANDARD_MESSAGE
from .external_browser import external_browser_environment
from .message_box import ChineseMessageButtons, friendly_error as _friendly_error
from .message_box_text import install_chinese_message_box_buttons
from .official_source_dialog import OfficialSourceDialog
from .page_widgets import configure_table, create_card, create_page, table_item
from .presentation import (
    format_local_date, format_local_datetime, software_support_text,
    standard_definition_source_text, standard_status_text,
)
from .record_detail import RecordDetailPage
from .record_table import HomeRecentTable, RecordTable, StandardTable
from .settings_page import SettingsPage
from .standard_ui import standard_adapter
from .task_card import TaskCard, TaskCardGrid
from .window_placement import WindowPlacement
from .wheel_safe_combo import WheelSafeComboBox


_TRIAL_LIBRARY_TITLE = "行业指标试算"
_TRIAL_NOTICE = TRIAL_USE_NOTE
_LIBRARY_SCOPE = "仅目录内的强制性国家标准可独立评价。引用标准仅供补充解释。设备能效（如 GB 47834—2026）及碳排放标准超出评价范围。"
_FORMAL_REQUIREMENT_HEADERS = ("产品类型", "指标", "单位", "1级上限", "2级上限", "3级上限")


_LOGGER = logging.getLogger(__name__)


def _backup_failure_message(exc: Exception) -> str:
    """创建备份失败时给用户的中文提示（H03）。

    ``_friendly_error`` 的兜底文案是面向**评价**的（“输入数据、单位”），对备份
    场景不适用；而 ``PermissionError`` 之类的 ``str(exc)`` 在英文系统上是纯英文，
    中文系统上又带着路径。因此备份走专用文案：技术细节（异常类型、errno、路径）
    一律只进日志，用户看到的是稳定、明确的中文失败原因。
    """
    detail = str(exc).strip()
    if not isinstance(exc, OSError) and detail and any("\u4e00" <= char <= "\u9fff" for char in detail):
        return f"创建备份失败：{detail}"
    return "创建备份失败：无法写入所选位置，请检查磁盘空间与文件权限，或更换保存位置后重试。"


def _restore_failure_message(exc: Exception) -> str:
    """恢复专用提示；不把未知后置错误说成原数据未变，技术详情只记日志。"""
    if isinstance(exc, RestoreSafetyError):
        # 既有后端消息区分未切换、已回滚与回滚失败，保留实际保护状态和处理建议。
        return str(exc)
    if isinstance(exc, (BackupValidationError, BadZipFile)):
        return "所选备份无效、已损坏或与当前版本不兼容。请选择有效的 UEBench 备份（.uebackup），或重新复制备份文件后重试。"
    if isinstance(exc, PermissionError):
        return "恢复备份失败：无法访问备份文件或数据目录。请检查读取和写入权限、关闭占用文件的程序，或将备份复制到可访问的位置后重试。"
    if isinstance(exc, (FileNotFoundError, IsADirectoryError, NotADirectoryError)):
        return "恢复备份失败：文件或目录路径不可用。请确认备份文件仍然存在，重新选择有效文件，并检查数据目录后重试。"
    if isinstance(exc, OSError):
        return "恢复备份失败：无法读写备份文件或数据目录。请检查文件路径、磁盘空间和访问权限后重试。"
    return "恢复未完成。请先核对当前记录状态，并保留恢复前的自动备份；如仍无法正常使用，请联系支持人员。"


# ---------------------------------------------------------------------------
# 标准「适用范围」（ECQ-RS05 §六 收尾）
# ---------------------------------------------------------------------------
#
# 所有标准共用同一个「适用范围」字段与同一个位置。文字只能来自**已确认的标准元数据**：
#
# 已确认的文字来自标准的桌面适配器或下方登记。缺少确认文字时显示待整理。
STANDARD_SCOPE_PENDING_LABEL = "适用范围尚待整理"


def standard_scope_text(standard_id: str | None) -> str:
    """标准「适用范围」：只有已确认登记的标准才有文字，其余如实显示待整理。"""

    if not standard_id:
        return STANDARD_SCOPE_PENDING_LABEL
    adapter = standard_adapter(standard_id)
    if adapter is not None and adapter.scope_text:
        return adapter.scope_text
    return STANDARD_SCOPE_PENDING_LABEL


def standard_scope_line(standard_id: str | None) -> str:
    """标准库详情里唯一的一行「适用范围」。

    已确认的标准显示 ``适用范围：<scope>``；未确认的标准只显示
    :data:`STANDARD_SCOPE_PENDING_LABEL`（该文字本身已经点名「适用范围」，不再重复字段名）。
    """

    text = standard_scope_text(standard_id)
    return text if text == STANDARD_SCOPE_PENDING_LABEL else f"适用范围：{text}"


class MainWindow(QMainWindow):
    def __init__(self, context: DesktopServices) -> None:
        super().__init__()
        install_chinese_message_box_buttons()
        self.context = context
        self._unsaved_editors = set()
        self._discard_prompt = None
        self.batch_roster = None
        #: ECQ-RS05 M3：「评价记录」只在首次进入时加载（或在被标记为待刷新后重进时
        #: 加载）。全局刷新只把它标记为脏，绝不为用户从未打开过的页面读取 200 条记录。
        self._records_loaded = False
        self._records_dirty = True
        self.setWindowTitle("单位产品能耗限额评价软件")
        self._placement = WindowPlacement(self, context.data_directory)
        self._message_buttons = ChineseMessageButtons.shared()
        self._settings_from_home = False
        self._trial_library = False
        self.setStyleSheet(APP_STYLE)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(242)
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(8, 24, 8, 18)
        side_layout.addWidget(BrandLabel(), 0, Qt.AlignmentFlag.AlignHCenter)
        brand_caption = QLabel("单位产品能耗限额\n评价软件")
        brand_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side_layout.addWidget(brand_caption)
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setIconSize(QSize(18, 18))
        self.pages = QStackedWidget()
        batch_navigation = QPushButton("批量对标工作台")
        batch_navigation.setIcon(self._icon("records"))
        batch_navigation.clicked.connect(self.open_batch_workbench)
        side_layout.addWidget(batch_navigation)
        side_layout.addWidget(self.navigation, 1)
        settings = QPushButton("设置")
        settings.setObjectName("sidebarSettings")
        settings.setIcon(self._icon("settings"))
        settings.setIconSize(QSize(18, 18))
        settings.clicked.connect(lambda: self.navigate("settings"))
        side_layout.addWidget(settings)
        layout.addWidget(self.sidebar)
        content_host = QWidget()
        content_layout = QHBoxLayout(content_host)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.addStretch()
        self.pages.setMaximumWidth(1440)
        content_layout.addWidget(self.pages, 1)
        content_layout.addStretch()
        layout.addWidget(content_host, 1)
        self.setCentralWidget(central)

        self.evaluation = EvaluationController(context.application, context.data_directory, self)
        self.drafts = FormDrafts(self)
        self.draft_button = self.evaluation.page.draft_button
        self.draft_button.clicked.connect(self.drafts.choose)
        self.drafts.refresh()
        self.evaluation.editor_changed.connect(self._track_draft)
        self.evaluation.editor_saved.connect(self._finish_draft)
        self.evaluation.readiness_changed.connect(self.refresh_formal_evaluation_readiness)
        self.evaluation.navigation_requested.connect(lambda: self.navigate("evaluation"))
        self.evaluation.source_requested.connect(self.open_official_source)
        self.evaluation.record_saved.connect(self._evaluation_saved)
        self.evaluation.record_requested.connect(self.view_record)
        self.evaluation.export_requested.connect(self.export_word_record)
        self._bind_evaluation_widgets()

        page_builders = [
            ("home", self._build_home),
            ("standards", self._build_standards),
            ("evaluation", lambda: self.evaluation.page),
            ("records", self._build_records),
            ("settings", self._build_settings),
        ]
        self.page_widgets = {}
        for key, builder in page_builders:
            self.page_widgets[key] = builder()
            self.pages.addWidget(self.page_widgets[key])
        self.page_widgets["standard_detail"] = self._build_standard_detail()
        self.pages.addWidget(self.page_widgets["standard_detail"])
        self.record_detail_page = RecordDetailPage()
        self._return_ledger = None
        self.record_detail_page.back_requested.connect(self._back_from_record)
        self.record_detail_page.export_requested.connect(self.export_word_record)
        self.record_detail_page.source_requested.connect(self.open_official_source)
        self.page_widgets["record_detail"] = self.record_detail_page
        self.pages.addWidget(self.record_detail_page)
        self._navigation_rows: dict[str, int] = {}
        for key, title, icon_name in (
            ("home", "首页", "home"),
            ("standards", "标准库", "standards"),
            ("evaluation", "新建对标", "new"),
            ("records", "对标记录", "records"),
        ):
            item = QListWidgetItem(self._icon(icon_name), title)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self._navigation_rows[key] = self.navigation.count()
            self.navigation.addItem(item)
        # 先把首页设为当前项再连信号：否则 setCurrentRow(0) 会立刻触发一次
        # `_page_changed(0)`，紧接着的 `refresh_all()` 又把首页刷新一遍——同一份
        # 标准定义在一次构造里被完整解析两遍。最终状态与从前一致（页面栈默认就是
        # 第 0 页，首页刷新与就绪检查都由 refresh_all 完成）。
        self.navigation.setCurrentRow(0)
        self.navigation.currentRowChanged.connect(self._page_changed)
        self.navigation.itemClicked.connect(self._navigation_clicked)
        self.sidebar.hide()
        self.refresh_all()

    @staticmethod
    def _icon(name: str) -> QIcon:
        source = Path(__file__).resolve().parents[1] / "resources" / "icons" / f"{name}.svg"
        return QIcon(str(source))

    def showEvent(self, event):
        super().showEvent(event)
        self._placement.shown()

    def closeEvent(self, event):
        if self.isVisible() and self._unsaved_editors:
            event.ignore()
            if self._discard_prompt is None:
                box = QMessageBox(QMessageBox.Icon.Question, "退出前保留草稿？",
                                  "仍有未生成记录的输入。保留后可在新建对标页继续录入，放弃会删除当前编辑的草稿。",
                                  QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                  QMessageBox.StandardButton.Cancel, self)
                box.button(QMessageBox.StandardButton.Save).setText("保留草稿并退出")
                box.setDefaultButton(QMessageBox.StandardButton.Cancel)
                box.button(QMessageBox.StandardButton.Discard).setText("放弃录入并退出")
                box.finished.connect(self._finish_close)
                self._discard_prompt = box
                box.open()
            return
        self._placement.save()
        super().closeEvent(event)

    def _finish_close(self, choice):
        self._discard_prompt.deleteLater()
        self._discard_prompt = None
        if choice == QMessageBox.StandardButton.Discard:
            for editor in self._unsaved_editors:
                self.drafts.finish(editor)
        elif choice == QMessageBox.StandardButton.Save:
            if not self.drafts.flush():
                QMessageBox.warning(self, "草稿保存失败", "未退出，请检查数据目录权限或磁盘空间。")
                return
        else:
            return
        self._unsaved_editors.clear()
        self.close()

    def navigate(self, key: str, *, trials_only: bool = False) -> None:
        if key not in self.page_widgets:
            return
        if key == "settings":
            if self.pages.currentWidget() is not self.page_widgets["settings"]:
                self._settings_from_home = self.pages.currentWidget() is self.page_widgets["home"]
        if key == "evaluation":
            self.evaluation.on_enter()
        self.pages.setCurrentWidget(self.page_widgets[key])
        self.sidebar.setVisible(key != "home" and not (key == "settings" and self._settings_from_home))
        self.settings_page.home_button.setVisible(key == "settings" and self._settings_from_home)
        context_key = "standards" if key == "standard_detail" else "records" if key == "record_detail" else key
        with QSignalBlocker(self.navigation):
            self.navigation.setCurrentRow(self._navigation_rows.get(context_key, -1))
        if key == "home":
            self.refresh_home()
        elif key == "standards" and self._trial_library != trials_only:
            self._trial_library = trials_only
            self.standard_library_title.setText(_TRIAL_LIBRARY_TITLE if trials_only else "标准库")
            self.standard_trial_notice.setVisible(trials_only)
            self.standard_all_button.setVisible(trials_only)
            self._clear_standard_filters()
            self.standard_search.setFocus()
        elif key == "records" and (self._records_dirty or not self._records_loaded):
            self.refresh_records()
        elif key == "settings":
            self.refresh_settings()
        self.refresh_formal_evaluation_readiness()

    def _build_home(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout.setContentsMargins(36, 30, 36, 28)
        layout.setSpacing(26)
        header = QHBoxLayout()
        header.addWidget(BrandLabel())
        title = QLabel("单位产品能耗限额评价软件")
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 30px; font-weight: 800; color: #18364F;")
        header.addWidget(title, 1)
        settings = QPushButton("设置")
        settings.setObjectName("homeSettings")
        settings.setIcon(self._icon("settings"))
        settings.setIconSize(QSize(18, 18))
        settings.clicked.connect(lambda: self.navigate("settings"))
        header.addWidget(settings)
        layout.addLayout(header)
        batch, batch_layout = create_card()
        batch_row = QHBoxLayout()
        batch_text = QVBoxLayout()
        batch_title = QLabel("批量对标工作台")
        batch_title.setProperty("class", "sectionTitle")
        batch_text.addWidget(batch_title)
        guidance = QLabel("导入 XLSX、CSV 或粘贴企业名单，核对标准后逐项办理。")
        guidance.setWordWrap(True)
        batch_text.addWidget(guidance)
        batch_row.addLayout(batch_text, 1)
        self.batch_start = QPushButton("打开工作台")
        self.batch_start.setProperty("role", "primary")
        self.batch_start.clicked.connect(self.open_batch_workbench)
        batch_row.addWidget(self.batch_start)
        batch_layout.addLayout(batch_row)
        layout.addWidget(batch)
        tasks = TaskCardGrid()
        self.home_task_buttons = {}
        for key, title, icon_name, detail in (
            ("standards", "查找适用标准", "standards", "按产品查标准和适用范围"),
            ("evaluation", "新建对标", "new", "选煤、焦炭、水泥"),
            ("trials", _TRIAL_LIBRARY_TITLE, "standards", "其他行业按指标试算，单独标记结果"),
            ("records", "对标记录", "records", "回读既有评价，查看依据与报告"),
        ):
            button = TaskCard(title, self._icon(icon_name), detail=detail)
            if key == "evaluation":
                self.home_start_evaluation = button
                button.clicked.connect(self.start_formal_evaluation)
            elif key == "trials":
                button.clicked.connect(lambda: self.navigate("standards", trials_only=True))
            else:
                button.clicked.connect(lambda _=False, target=key: self.navigate(target))
            self.home_task_buttons[key] = button
            tasks.add_card(button)
        layout.addWidget(tasks)
        self.home_compatibility_notice = QLabel("")
        self.home_compatibility_notice.setWordWrap(True)
        self.home_compatibility_notice.setStyleSheet("color: #B9484A;")
        self.home_compatibility_notice.hide()
        layout.addWidget(self.home_compatibility_notice)
        card, card_layout = create_card()
        row = QHBoxLayout()
        heading = QLabel("最近正式对标")
        heading.setProperty("class", "sectionTitle")
        row.addWidget(heading)
        scope = QLabel(GRADE_SCOPE)
        scope.setWordWrap(True)
        row.addWidget(scope, 1)
        all_records = QPushButton("查看全部")
        self.home_all_records = all_records
        all_records.clicked.connect(lambda: self.navigate("records"))
        row.addWidget(all_records)
        self.home_retry = QPushButton("重试")
        self.home_retry.clicked.connect(self.refresh_home)
        self.home_retry.hide()
        row.addWidget(self.home_retry)
        card_layout.addLayout(row)
        self.home_recent = HomeRecentTable(0, 6)
        self.home_recent.setHorizontalHeaderLabels(["企业名称", "统计期", "标准", "核心结果", "评价时间", "操作"])
        configure_table(self.home_recent)
        self.home_recent.horizontalHeader().setStretchLastSection(False)
        self.home_recent.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.home_recent.setWordWrap(True)
        self.home_recent.verticalHeader().setDefaultSectionSize(48)
        self.home_recent.itemDoubleClicked.connect(lambda *_: self._open_home_record())
        card_layout.addWidget(self.home_recent)
        self.home_recent_notice = QLabel("暂无对标记录")
        self.home_recent_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.home_recent_notice.setMinimumHeight(64)
        card_layout.addWidget(self.home_recent_notice)
        self.home_empty_start = QPushButton("新建对标")
        self.home_empty_start.setProperty("role", "secondary")
        self.home_empty_start.clicked.connect(self.start_formal_evaluation)
        card_layout.addWidget(self.home_empty_start, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _open_home_record(self, record_id: str | None = None) -> None:
        if record_id is None:
            item = self.home_recent.item(self.home_recent.currentRow(), 0)
            record_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not record_id:
            return
        self.view_record(record_id)

    def _build_standards(self) -> QWidget:
        self.standard_library_title = QLabel("标准库")
        page, layout = create_page("标准库", self.standard_library_title)
        self.standard_trial_notice = QLabel(_TRIAL_NOTICE)
        self.standard_trial_notice.setWordWrap(True)
        self.standard_trial_notice.hide()
        layout.addWidget(self.standard_trial_notice)
        scope_note = QLabel(_LIBRARY_SCOPE)
        scope_note.setWordWrap(True)
        layout.addWidget(scope_note)
        controls = QHBoxLayout()
        self.standard_search = QLineEdit()
        self.standard_search.setPlaceholderText("搜索标准编号、名称或适用对象")
        self.standard_search.setAccessibleName("搜索标准编号、名称或适用对象")
        self.standard_search.setClearButtonEnabled(True)
        self.standard_search.textChanged.connect(self._filter_standards)
        self.standard_status_filter = WheelSafeComboBox()
        self.standard_status_filter.setAccessibleName("标准状态")
        self.standard_status_filter.addItems(["全部标准状态", "当前有效", "尚未实施", "历史/已替代", "待确认"])
        self.standard_status_filter.currentIndexChanged.connect(self._filter_standards)
        controls.addWidget(self.standard_search, 1)
        controls.addWidget(self.standard_status_filter)
        self.standard_all_button = QPushButton("查看全部标准")
        self.standard_all_button.clicked.connect(lambda: self.navigate("standards"))
        self.standard_all_button.hide()
        controls.addWidget(self.standard_all_button)
        self.standard_retry = QPushButton("重试")
        self.standard_retry.clicked.connect(self.refresh_standards)
        self.standard_retry.hide()
        controls.addWidget(self.standard_retry)
        layout.addLayout(controls)
        self.standard_table = StandardTable(0, 5)
        self.standard_table.setHorizontalHeaderLabels(["标准编号", "标准名称", "标准状态", "实施日期", "软件用途"])
        configure_table(self.standard_table)
        self.standard_table.itemSelectionChanged.connect(self.refresh_standard_detail)
        self.standard_table.cellClicked.connect(lambda row, column: self.show_standard_detail() if column in (0, 1) else None)
        self.standard_table.itemActivated.connect(lambda *_: self.show_standard_detail())
        self.standard_table.itemDoubleClicked.connect(lambda *_: self.show_standard_detail())
        self.standard_table.setWordWrap(True)
        self.standard_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.standard_table.horizontalHeader().setStretchLastSection(False)
        self.standard_table.verticalHeader().setDefaultSectionSize(48)
        layout.addWidget(self.standard_table, 1)
        actions = QHBoxLayout()
        self.standard_library_detail_button = QPushButton("查看详情")
        self.standard_library_detail_button.clicked.connect(self.show_standard_detail)
        self.standard_library_trial_button = QPushButton("开始试算")
        self.standard_library_trial_button.clicked.connect(self.open_industry_benchmark)
        self.standard_library_evaluate_button = QPushButton("正式评价")
        self.standard_library_evaluate_button.setProperty("role", "primary")
        self.standard_library_evaluate_button.clicked.connect(self.start_evaluation_for_selected_standard)
        actions.addWidget(self.standard_library_detail_button)
        actions.addWidget(self.standard_library_trial_button)
        actions.addWidget(self.standard_library_evaluate_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.standard_count_label = QLabel("")
        counts = QHBoxLayout()
        counts.addWidget(self.standard_count_label)
        self.edition_counts = QLabel()
        self.edition_counts.setWordWrap(True)
        counts.addWidget(self.edition_counts, 1)
        layout.addLayout(counts)
        self.standard_clear_filters = QPushButton("清除筛选")
        self.standard_clear_filters.clicked.connect(self._clear_standard_filters)
        self.standard_clear_filters.hide()
        layout.addWidget(self.standard_clear_filters, 0, Qt.AlignmentFlag.AlignLeft)
        return page

    def _build_standard_detail(self) -> QWidget:
        self.standard_detail_title = QLabel("标准详情")
        page, layout = create_page("标准详情", self.standard_detail_title)
        back = QPushButton("返回标准库")
        back.setIcon(self._icon("back"))
        back.setIconSize(QSize(18, 18))
        back.clicked.connect(lambda: self.navigate("standards", trials_only=self._trial_library))
        layout.insertWidget(0, back, 0, Qt.AlignmentFlag.AlignLeft)
        actions = QHBoxLayout()
        actions.addStretch()
        self.standard_official_status = QLabel(NO_OFFICIAL_SOURCE_LABEL)
        self.standard_official_button = QPushButton(VIEW_OFFICIAL_SOURCE_BUTTON_TEXT)
        self.standard_official_button.clicked.connect(self.open_selected_standard)
        self.standard_evaluate_button = QPushButton("正式评价")
        self.standard_evaluate_button.setProperty("role", "primary")
        self.standard_evaluate_button.clicked.connect(self.start_evaluation_for_selected_standard)
        actions.addWidget(self.standard_official_status)
        actions.addWidget(self.standard_official_button)
        self.industry_button = QPushButton("开始试算")
        self.industry_button.hide()
        self.industry_button.clicked.connect(self.open_industry_benchmark)
        actions.addWidget(self.industry_button)
        actions.addWidget(self.standard_evaluate_button)
        layout.addLayout(actions)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.standard_detail_scroll = scroll
        content = QWidget()
        blocks = QVBoxLayout(content)
        blocks.setContentsMargins(0, 0, 8, 0)
        blocks.setSpacing(20)
        self.standard_confirmation_label = QLabel("")
        self.standard_detail_label = QLabel("")
        self.standard_requirements_notice = QLabel("")
        self.standard_indicator_table = QTableWidget(0, 6)
        self.standard_indicator_table.setHorizontalHeaderLabels(_FORMAL_REQUIREMENT_HEADERS)
        configure_table(self.standard_indicator_table)
        self.standard_indicator_table.horizontalHeader().setStretchLastSection(False)
        self.standard_indicator_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.standard_indicator_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.standard_indicator_table.setWordWrap(True)
        self.standard_indicator_table.itemSelectionChanged.connect(self._show_trial_indicator_basis)
        self.standard_requirements_basis = QLabel("")
        self.standard_requirements_basis.setTextFormat(Qt.TextFormat.PlainText)
        self.standard_metadata = QLabel("")
        self.standard_technical_details = QLabel("")
        self.standard_technical_details.setTextFormat(Qt.TextFormat.PlainText)
        self.standard_technical_details.hide()
        self.standard_technical_toggle = QToolButton()
        self.standard_technical_toggle.setText("技术追溯")
        self.standard_technical_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.standard_technical_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.standard_technical_toggle.setCheckable(True)
        self.standard_technical_toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.standard_technical_toggle.toggled.connect(self._set_standard_technical_details_visible)
        for title, widgets in (
            ("基本信息", [self.standard_metadata, self.standard_confirmation_label, self.standard_technical_toggle, self.standard_technical_details]),
            ("适用范围", [self.standard_detail_label]),
            ("标准要求", [self.standard_requirements_notice, self.standard_requirements_basis, self.standard_indicator_table]),
        ):
            card, body = create_card()
            heading = QLabel(title)
            heading.setProperty("class", "sectionTitle")
            body.addWidget(heading)
            for widget in widgets:
                if isinstance(widget, QLabel):
                    widget.setWordWrap(True)
                    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                if widget is self.standard_technical_toggle:
                    body.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
                else:
                    body.addWidget(widget)
            blocks.addWidget(card)
        blocks.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        return page

    def _set_standard_technical_details_visible(self, expanded: bool) -> None:
        self.standard_technical_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.standard_technical_details.setVisible(expanded)

    def show_standard_detail(self) -> None:
        if self.pages.currentWidget() is self.page_widgets["standard_detail"]:
            return
        if self._selected_library_standard_id() is None:
            return
        self.refresh_standard_detail()
        self.standard_detail_scroll.verticalScrollBar().setValue(0)
        self.navigate("standard_detail")

    def _build_records(self) -> QWidget:
        page, layout = create_page("正式对标记录")
        self._record_page = 1
        controls = QHBoxLayout()
        self.record_search = QLineEdit()
        self.record_search.setPlaceholderText("搜索全部记录的企业、标准或历史业务文本")
        self.record_search.setAccessibleName("搜索正式对标记录")
        self.record_search.setClearButtonEnabled(True)
        self.record_status_filter = WheelSafeComboBox()
        self.record_status_filter.setAccessibleName("结果状态")
        self.record_status_filter.addItems(["全部结果状态", "1级", "2级", "3级", "未达3级", "不完整", "不适用", "无法判定", "分项结果", "记录损坏"])
        self.record_search_timer = QTimer(self)
        self.record_search_timer.setSingleShot(True)
        self.record_search_timer.setInterval(200)
        self.record_search_timer.timeout.connect(self._record_filters_changed)
        self.record_search.textChanged.connect(lambda *_: self.record_search_timer.start())
        self.record_status_filter.currentIndexChanged.connect(self._record_filters_changed)
        refresh = QPushButton("刷新 / 重试")
        refresh.clicked.connect(self.refresh_records)
        delete = QPushButton("删除选中记录")
        delete.setProperty("role", "danger")
        self.record_delete_button = delete
        delete.setEnabled(False)
        delete.clicked.connect(self.delete_selected_record)
        controls.addWidget(self.record_search, 1)
        controls.addWidget(self.record_status_filter)
        controls.addWidget(refresh)
        layout.addLayout(controls)
        actions = QHBoxLayout()
        ledger = QPushButton("企业汇总台账")
        ledger.setProperty("role", "primary")
        ledger.clicked.connect(self.open_management_records)
        actions.addWidget(ledger)
        recycle = QPushButton("回收站")
        recycle.clicked.connect(self.restore_deleted_record)
        actions.addWidget(recycle)

        actions.addWidget(QLabel("按企业名单核对正式与试算结果，导出汇总表。"))
        actions.addStretch()
        actions.addWidget(delete)
        layout.addLayout(actions)
        self.record_table = RecordTable(0, 7)
        self.record_table.setHorizontalHeaderLabels(["企业名称", "统计期", "标准", "核心结果", "结果状态", "评价时间", "操作"])
        configure_table(self.record_table)
        self.record_table.setWordWrap(True)
        self.record_table.horizontalHeader().setStretchLastSection(False)
        self.record_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.record_table.verticalHeader().setDefaultSectionSize(48)
        self.record_table.itemDoubleClicked.connect(lambda *_: self.view_selected_record())
        self.record_table.itemActivated.connect(lambda *_: self.view_selected_record())
        self.record_table.itemSelectionChanged.connect(self._sync_record_actions)
        layout.addWidget(self.record_table, 1)
        foot = QHBoxLayout()
        self.record_count_label = QLabel("")
        self.record_previous = QPushButton("上一页")
        self.record_next = QPushButton("下一页")
        self.record_empty_action = QPushButton("新建对标")
        self.record_empty_action.clicked.connect(self._record_empty_action_clicked)
        self.record_empty_action.hide()
        self.record_previous.clicked.connect(lambda: self._change_record_page(-1))
        self.record_next.clicked.connect(lambda: self._change_record_page(1))
        foot.addWidget(self.record_count_label, 1)
        foot.addWidget(self.record_empty_action)
        foot.addWidget(self.record_previous)
        foot.addWidget(self.record_next)
        layout.addLayout(foot)
        return page

    def _clear_standard_filters(self) -> None:
        self.standard_search.blockSignals(True)
        self.standard_status_filter.blockSignals(True)
        self.standard_search.clear()
        self.standard_status_filter.setCurrentIndex(0)
        self.standard_search.blockSignals(False)
        self.standard_status_filter.blockSignals(False)
        self.refresh_standards()

    def _record_empty_action_clicked(self) -> None:
        if self.record_search.text() or self.record_status_filter.currentIndex():
            self.record_search.blockSignals(True)
            self.record_status_filter.blockSignals(True)
            self.record_search.clear()
            self.record_status_filter.setCurrentIndex(0)
            self.record_search.blockSignals(False)
            self.record_status_filter.blockSignals(False)
            self._record_filters_changed()
        else:
            self.start_formal_evaluation()

    def _back_from_record(self):
        dialog = self._return_ledger
        self._return_ledger = None
        self.navigate("records")
        if dialog is not None:
            dialog.open()

    def _batch_store(self):
        if self.batch_roster is None:
            self.batch_roster = self.context.create_batch_roster()
        return self.batch_roster

    def open_batch_workbench(self):
        from .batch_workbench import BatchWorkbench
        try:
            store = self._batch_store()
            store.reload()
            if any(task.record_key for task in store.rows):
                from uebench.application.management_records import load_ledger
                rows, errors = load_ledger(self.context.application, self.context.trial_archive)
                if errors:
                    QMessageBox.warning(self, "部分试算记录无法读取", "本次未更新批次记录的关联状态。\n" + "\n".join(map(str, errors)))
                else:
                    store.reconcile_records(rows)
            standards = self.context.application.list_library_standards()
            dialog = BatchWorkbench(store, standards, self)
        except (ValueError, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, "批次读取失败", str(exc))
            return
        dialog.start_requested.connect(lambda task_id: self._open_batch_entry(dialog, task_id))
        dialog.result_requested.connect(lambda task_id: self._open_batch_result(dialog, task_id))
        dialog.ledger_requested.connect(lambda: self.open_management_records(workbench=dialog))
        dialog.exec()
        dialog.deleteLater()

    def _open_batch_result(self, workbench, task_id, *, back_label="返回批量对标工作台"):
        task = self._batch_store().get(task_id)
        if task.record_kind == "正式记录":
            dialog = QDialog(workbench)
            dialog.setWindowTitle(f"{task.organization} · 已保存评价")
            region = dialog.screen().availableGeometry()
            dialog.resize(min(1000, region.width() - 40), min(740, region.height() - 64))
            layout = QVBoxLayout(dialog)
            page = RecordDetailPage(back_label=back_label)
            page.back_requested.connect(dialog.accept)
            page.export_requested.connect(self.export_word_record)
            page.source_requested.connect(self.open_official_source)
            layout.addWidget(page)
            self._load_record_detail(task.record_key, page)
        else:
            from uebench.application.management_records import read_trial
            from .industry_benchmark import ResultDialog
            try:
                rows, errors = self.context.trial_archive.load()
                row = next((r for r in rows if r.key == task.record_key), None)
                if row is None:
                    raise ValueError("试算记录不可读取。" + "\n".join(errors))
                dialog = ResultDialog(read_trial(row), self.context.application, workbench)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(workbench, "无法打开试算记录", str(exc))
                return
        dialog.exec()
        dialog.deleteLater()

    def _open_batch_entry(self, workbench, task_id):
        from .batch_entry import BatchFormalDialog, setup_trial
        store = self._batch_store()
        task = store.get(task_id)
        standard = self._library_standard(task.standard_id)
        adapter = standard_adapter(task.standard_id)
        if standard is None or adapter is None:
            QMessageBox.warning(workbench, "无法办理", "当前版本缺少该标准的评价入口。")
            return
        try:
            if adapter.editor:
                reason = self.context.application.formal_evaluation_block_message()
                if reason:
                    QMessageBox.warning(workbench, "正式评价不可用", reason)
                    return
                dialog = BatchFormalDialog(self.context, store, task, standard, adapter.editor, workbench)
            elif adapter.trial_dialog:
                dialog = adapter.trial_dialog(standard, self.context.application, workbench)
                setup_trial(dialog, store, task, self.context.trial_archive)
            else:
                raise ValueError("当前标准尚无可办理的表单。")
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if accepted:
                self.mark_records_dirty()
                self.refresh_home()
            workbench.refresh(prefer_next_after=task_id if accepted else None)
            if accepted and getattr(dialog, "continue_after_save", False):
                selected = workbench.selected_id()
                if selected and store.get(selected).state != "已完成":
                    QTimer.singleShot(0, workbench, lambda: workbench.start_row(selected))
        except (ValueError, OSError, RuntimeError) as exc:
            QMessageBox.warning(workbench, "批次办理未完成", str(exc))

    def open_management_records(self, *, workbench=None):
        from .management_records import ManagementRecordsDialog
        try:
            store = self._batch_store()
            dialog = ManagementRecordsDialog(self.context, workbench or self, roster=store)
        except Exception as exc:
            QMessageBox.warning(self, "台账读取失败", _friendly_error(exc, "读取记录"))
            return
        dialog.batch_result_requested.connect(
            lambda task_id: self._open_batch_result(dialog, task_id, back_label="返回企业汇总台账")
        )
        dialog.exec()
        if dialog.return_to_batch and workbench is None:
            self.open_batch_workbench()

    def _record_filters_changed(self, *_args) -> None:
        self.record_search_timer.stop()
        self._record_page = 1
        self.refresh_records()

    def _change_record_page(self, delta: int) -> None:
        self._record_page = max(1, self._record_page + delta)
        self.refresh_records()

    def _build_settings(self) -> QWidget:
        build = current_trial_build()
        distribution = {"source": "源码运行", "executable": "独立程序（未嵌入构建身份）"}.get(build.kind)
        if not distribution:
            distribution = {"candidate": "候选构建", "release": "发布构建"}.get(build.build_channel, "未确认发行渠道")
        self.settings_page = SettingsPage(
            software_version=__version__,
            candidate_id=build.candidate_id,
            distribution=distribution,
            standard_library_version=self._standard_library_version_text(),
            data_directory=str(self.context.data_directory),
            parent=self,
        )
        self.settings_page.home_button.clicked.connect(lambda: self.navigate("home"))
        self.settings_page.create_backup_requested.connect(self.create_backup)
        self.settings_page.migration_requested.connect(self.create_migration)
        self.settings_page.restore_backup_requested.connect(self.restore_backup)
        self.settings_page.open_data_directory_requested.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.context.data_directory)))
        )
        self.settings_page.view_diagnostics_requested.connect(self.show_diagnostics)
        self.settings_page.copy_diagnostics_requested.connect(self.copy_diagnostics)
        self.settings_page.help_requested.connect(self.show_user_help)
        self.settings_page.package_history_requested.connect(self.show_package_history)
        self.help_shortcut = QShortcut(QKeySequence("F1"), self)
        self.help_shortcut.activated.connect(self.show_user_help)
        return self.settings_page

    def show_user_help(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("使用帮助")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.resize(620, 300)
        layout = QVBoxLayout(dialog)
        summary = QLabel(
            "在「批量对标工作台」导入或粘贴企业清单，逐项办理。资料不齐时可标记缺项，核对后可先导出已完成的记录。\n\n"
            "单项正式评价从「新建对标」进入，符合保存条件时自动生成记录。指标试算从「标准库」进入，选择产品和工况，填写数据、核对结果后保存试算。\n\n"
            "等级按所选标准和适用指标分别判定。在「对标记录」查看正式历史，在「企业汇总台账」检索记录并导出 Excel 汇总表和 Word 报告。\n\n"
            "备份、恢复及换机步骤见「设置」的「数据与备份」。"
        )
        summary.setWordWrap(True)
        layout.addWidget(summary, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        manual = buttons.addButton("打开用户手册", QDialogButtonBox.ButtonRole.ActionRole)
        manual.clicked.connect(dialog.accept)
        dialog.accepted.connect(self.open_user_manual)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()

    def open_user_manual(self) -> None:
        path = locate_user_manual()
        if path is None:
            QMessageBox.warning(self, "用户手册", "找不到用户手册，请检查软件安装目录或源码中的文档。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("用户手册")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        available = dialog.screen().availableGeometry()
        dialog.resize(min(820, available.width() - 40), min(640, available.height() - 64))
        layout = QVBoxLayout(dialog)
        content = QTextBrowser()
        content.setOpenLinks(False)
        content.anchorClicked.connect(lambda url: self._open_manual_link(content, url))
        content.setSource(QUrl.fromLocalFile(str(path)), QTextDocument.ResourceType.MarkdownResource)
        layout.addWidget(content, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        back = buttons.addButton("返回", QDialogButtonBox.ButtonRole.ActionRole)
        back.setEnabled(False)
        back.clicked.connect(content.backward)
        content.backwardAvailable.connect(back.setEnabled)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()

    @staticmethod
    def _open_manual_link(content: QTextBrowser, url: QUrl) -> None:
        url = content.source().resolved(url)
        if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() == ".md":
            if not Path(url.toLocalFile()).is_file():
                QMessageBox.warning(content, "用户手册", "找不到所链接的文档。")
                return
            content.setSource(url, QTextDocument.ResourceType.MarkdownResource)
            if url.hasFragment():
                # Qt renders Markdown headings without anchors.
                block = content.document().firstBlock()
                while block.isValid():
                    if block.blockFormat().headingLevel() > 0:
                        heading = block.text().strip().lower().replace(" ", "-")
                        slug = "".join(char for char in heading if char.isalnum() or char in "-_")
                        if slug == url.fragment():
                            cursor = content.textCursor()
                            cursor.setPosition(block.position())
                            content.setTextCursor(cursor)
                            content.ensureCursorVisible()
                            break
                    block = block.next()
        elif url.scheme() in {"https", "http"}:
            with external_browser_environment():
                QDesktopServices.openUrl(url)

    def show_package_history(self):
        try:
            entries = self.context.application.list_package_history(100)
        except Exception as exc:
            QMessageBox.warning(self, "读取标准包安装记录失败", _friendly_error(exc, "读取安装记录"))
            return
        lines = [f"{format_local_datetime(item.installed_at)}　{item.data_version}　"
                 f"{item.standard_count} 项标准 / {item.rule_count} 条规则" for item in entries]
        QMessageBox.information(self, "最近 100 次标准包安装记录", "\n".join(lines) or "尚无标准包安装记录。")

    def _navigation_clicked(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        # 行变化已通过 currentRowChanged 导航；仅补当前父入口的重复点击。
        if item.flags() & Qt.ItemFlag.ItemIsEnabled and (
            self.pages.currentWidget() is not self.page_widgets.get(key) or (key == "standards" and self._trial_library)
        ):
            self.navigate(key)

    def _page_changed(self, index: int) -> None:
        if index < 0:
            return
        item = self.navigation.item(index)
        if item and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.navigate(item.data(Qt.ItemDataRole.UserRole))

    def refresh_all(self) -> None:
        self.refresh_home()
        self.refresh_standards()
        self.evaluation.refresh_standard_combo()
        # 记录页只标记待刷新：全局刷新不再为用户没打开过的页面读取 200 条记录。
        self.mark_records_dirty()
        self.refresh_settings()
        self.refresh_formal_evaluation_readiness()

    def _standard_library_version_text(self) -> str:
        try:
            version = self.context.application.standard_library_version()
        except Exception:
            version = None
        return str(version) if version else "未安装"

    def refresh_settings(self) -> None:
        page = getattr(self, "settings_page", None)
        if page is not None:
            page.set_standard_library_version(self._standard_library_version_text())

    def refresh_formal_evaluation_readiness(self) -> None:
        try:
            message = self.context.application.formal_evaluation_block_message()
        except Exception:
            message = FORMAL_EVALUATION_INSTALLATION_MESSAGE
        message = str(message).strip() if message else None
        # 新建入口和计算共用已从正式评价选择路径加载的标准。
        if message is None and self.evaluation.current_standard is None:
            message = NO_FORMAL_STANDARD_MESSAGE
        can_start = message is None
        if hasattr(self, "home_compatibility_notice"):
            self.home_compatibility_notice.setText(message or "")
            self.home_compatibility_notice.setVisible(message is not None)
            self.home_start_evaluation.setEnabled(can_start)
            self.home_empty_start.setEnabled(can_start)
            if hasattr(self, "record_empty_action"):
                clearing_filters = bool(self.record_search.text() or self.record_status_filter.currentIndex())
                self.record_empty_action.setEnabled(clearing_filters or can_start)
        for button in (self.standard_evaluate_button, self.standard_library_evaluate_button):
            supported = bool(button.property("formalSupport"))
            button.setEnabled(can_start and supported)
            button.setToolTip(message if supported and message else "")
        self.evaluation.apply_readiness(message)

    def refresh_home(self) -> None:
        try:
            self._refresh_home_data()
        except Exception:
            _LOGGER.exception("首页读取失败")
            self.home_recent.setRowCount(0)
            self.home_recent.hide()
            self.home_empty_start.hide()
            self.home_all_records.hide()
            self.home_recent_notice.setText("最近对标读取失败")
            self.home_recent_notice.show()
            self.home_retry.show()

    def _refresh_home_data(self) -> None:
        records = self.context.application.list_recent_evaluations(6)
        self.home_recent.setRowCount(0)
        self.home_retry.hide()
        self.home_all_records.setVisible(bool(records))
        self.home_recent_notice.setText("暂无对标记录")
        self.home_recent_notice.setVisible(not records)
        self.home_recent.setVisible(bool(records))
        self.home_empty_start.setVisible(not records)
        for record in records:
            row = self.home_recent.rowCount()
            self.home_recent.insertRow(row)
            # 存储为 UTC；普通页面按本机时区显示到秒，不显示微秒。
            period, core = "未记录", "记录损坏" if record.is_corrupted else "未记录"
            if not record.is_corrupted:
                try:
                    request, result, _snapshot = self.context.application.get_evaluation(record.evaluation_id)
                    period = saved_period(request)
                    adapter = standard_adapter(result.standard_id)
                    recent_result = adapter.recent_result(request) if adapter and adapter.recent_result else None
                    if recent_result:
                        core = recent_result
                    elif result.results:
                        item = result.results[0]
                        number = (coal_display_value(item) if result.standard_id == GB29446_STANDARD_ID
                                  else self._format_result_number(item.actual_value))
                        core = f"{number} {item.unit} · {GRADE_LABELS[item.grade]}"
                except Exception:
                    core = "结果暂不可读"
            values = [
                record.organization_name or "未填写企业名称", period,
                record.standard_number, core, format_local_datetime(record.created_at), "查看",
            ]
            for column, value in enumerate(values):
                cell = table_item(value)
                cell.setData(Qt.ItemDataRole.UserRole, record.evaluation_id)
                cell.setToolTip(str(value))
                self.home_recent.setItem(row, column, cell)
            view_button = QPushButton("查看")
            view_button.setAccessibleName(f"查看 {values[0]} {period} {record.standard_number}")
            view_button.clicked.connect(lambda _=False, rid=record.evaluation_id: self._open_home_record(rid))
            self.home_recent.setCellWidget(row, 5, view_button)
        self.home_recent.fit_columns()

    def refresh_standards(self) -> None:
        self._library_standards = None
        self._filter_standards()

    def _filter_standards(self) -> None:
        try:
            self._refresh_standards_data()
            self.standard_retry.setVisible(not self.standard_table.rowCount() and not (self.standard_search.text() or self.standard_status_filter.currentIndex()))
        except Exception:
            self._library_standards = None
            _LOGGER.exception("标准目录读取失败")
            self.standard_table.setRowCount(0)
            self.edition_counts.clear()
            self.standard_count_label.setText("标准目录读取失败")
            self.standard_clear_filters.hide()
            self.standard_retry.show()
            self.refresh_standard_detail()

    def _refresh_standards_data(self) -> None:
        tokens = standard_search_text(self.standard_search.text()).split()
        application = self.context.application
        if getattr(self, "_library_standards", None) is None:
            standards = application.list_library_standards()
            self._library_origins = application.list_library_installed_origins()
            self._library_standards = {standard.id: standard for standard in standards}
        standards = self._library_standards.values()
        today = date.today()
        statuses = Counter()
        selected_status = self.standard_status_filter.currentText()
        self.standard_table.setRowCount(0)
        for standard in standards:
            if self._trial_library:
                adapter = standard_adapter(standard.id)
                if adapter is None or adapter.trial_dialog is None or supports_formal_evaluation(standard.id):
                    continue
            if tokens:
                searchable = standard_search_text(" ".join((
                    standard.number, standard.title, standard_scope_line(standard.id),
                    *(p.name for p in standard.products),
                )))
                if not all(token in searchable for token in tokens):
                    continue
            status = standard_status_text(standard, today)
            if selected_status == "历史/已替代":
                if status not in {"已替代", "已废止"}:
                    continue
            elif selected_status != "全部标准状态" and selected_status != status:
                continue
            statuses[status] += 1
            row = self.standard_table.rowCount()
            self.standard_table.insertRow(row)
            replacement = edition_replacement_notice(standard, today)
            values = [
                standard.number,
                standard.title,
                "\n".join(filter(None, (status, replacement))),
                format_local_date(standard.effective_date),
                software_support_text(standard),
            ]
            for column, value in enumerate(values):
                item = table_item(value)
                item.setData(Qt.ItemDataRole.UserRole, standard.id)
                self.standard_table.setItem(row, column, item)
        self.standard_table.fit_columns()
        filtered = bool(self.standard_search.text() or self.standard_status_filter.currentIndex())
        if self.standard_table.rowCount():
            count = f"共 {self.standard_table.rowCount()} 项标准"
        elif filtered:
            count = "没有匹配的标准"
        else:
            count = "暂无可试算的标准" if self._trial_library else "暂无配套标准"
        self.standard_count_label.setText(count)
        breakdown = " · ".join(f"{status} {statuses[status]}" for status in
                               ("当前有效", "尚未实施", "已替代", "已废止", "待确认") if statuses[status])
        self.edition_counts.setText(f"按今日统计　{breakdown}。历史统计期请核对适用版本。" if breakdown else "")
        self.standard_clear_filters.setVisible(not self.standard_table.rowCount() and filtered)
        if filtered and self.standard_table.rowCount() == 1:
            self.standard_table.selectRow(0)
        else:
            self.refresh_standard_detail()

    def _library_definition_source(self, standard: StandardDefinition) -> str:
        return standard_definition_source_text(standard, getattr(self, "_library_origins", {}))

    def _show_trial_indicator_basis(self) -> None:
        table = self.standard_indicator_table
        cell = table.item(table.currentRow(), 0)
        basis = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if basis:
            self.standard_requirements_basis.setText(basis)
            self.standard_requirements_basis.show()

    def _selected_library_standard_id(self) -> str | None:
        """当前标准库选中的标准 id；未选择时返回 ``None``。"""

        row = self.standard_table.currentRow()
        cell = self.standard_table.item(row, 0) if row >= 0 else None
        return cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None

    def _library_standard(self, standard_id: str | None) -> StandardDefinition | None:
        if not standard_id:
            return None
        return (getattr(self, "_library_standards", None) or {}).get(standard_id)

    def open_industry_benchmark(self):
        standard = self._library_standard(self._selected_library_standard_id())
        if standard is None:
            return
        adapter = standard_adapter(standard.id)
        if adapter is None or adapter.trial_dialog is None:
            return
        try:
            dialog = adapter.trial_dialog(standard, self.context.application, self)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "试算规则不可用", str(exc))
            return
        dialog.exec()

    def refresh_standard_detail(self) -> None:
        """Show the selected standard's 适用范围 line, then its limits."""
        if not hasattr(self, "standard_indicator_table"):
            return
        self.standard_indicator_table.setRowCount(0)
        self.standard_requirements_basis.clear()
        self.standard_requirements_basis.hide()
        self.standard_technical_toggle.setChecked(False)
        standard_id = self._selected_library_standard_id()
        standard = self._library_standard(standard_id)
        adapter = standard_adapter(standard.id) if standard else None
        has_trial = adapter is not None and adapter.trial_dialog is not None
        supported = standard is not None and supports_formal_evaluation(standard)
        in_formal_scope = standard_id is not None and supports_formal_evaluation(standard_id)
        self.standard_library_detail_button.setEnabled(standard is not None)
        for button in (self.industry_button, self.standard_library_trial_button):
            button.setVisible(has_trial)
            button.setEnabled(has_trial)
            role = "secondary" if supported else "primary"
            if button.property("role") != role:
                button.setProperty("role", role)
                button.style().unpolish(button)
                button.style().polish(button)
            button.setAccessibleDescription(_TRIAL_NOTICE)
        for button in (self.standard_evaluate_button, self.standard_library_evaluate_button):
            button.setVisible(supported)
            button.setProperty("formalSupport", supported)
        if standard is None:
            self.standard_detail_label.setText("选择标准后查看适用范围")
            self.standard_confirmation_label.setText("选择标准后查看软件用途与来源")
            self.standard_technical_toggle.hide()
            self.standard_technical_details.clear()
            self.standard_indicator_table.setVisible(False)
            self.standard_official_button.setEnabled(False)
            self.standard_official_button.hide()
            self.standard_official_status.show()
            self.standard_official_status.setText("请先选择标准")
            self.refresh_formal_evaluation_readiness()
            return
        self.standard_detail_title.setText(f"{standard.number} {standard.title}")
        self.standard_technical_toggle.show()
        self.standard_technical_details.setText(f"原文 SHA-256：{standard.source_sha256}")
        state = standard_status_text(standard, date.today())
        self.standard_metadata.setText("\n".join(filter(None, (
            f"标准状态：{state}",
            f"实施日期：{format_local_date(standard.effective_date)}",
            f"标准定义来源：{self._library_definition_source(standard)}",
            edition_replacement_notice(standard),
        ))))
        details = adapter.requirements(standard) if adapter and adapter.requirements else None
        product_header = "产品类型"
        if details is not None:
            requirements = details.notice
            product_header = details.product_header
        else:
            requirements = "软件接入及验收尚未完成，暂不展示未经确认的限值明细。"
        is_industry_trial = has_trial and not in_formal_scope
        scope = standard_scope_line(standard.id)
        if is_industry_trial and scope == STANDARD_SCOPE_PENDING_LABEL:
            scope = "下表列出软件可试算的产品和工艺。完整适用范围见标准原文。"
        self.standard_detail_label.setText(scope)
        confirmation = standard_confirmation_message(standard.id) if supported else "当前版本仅供查阅。"
        if is_industry_trial:
            confirmation = _TRIAL_NOTICE + "实际计算使用随软件提供的独立试算规则。"
        self.standard_confirmation_label.setText(confirmation + ("\n" + GRADE_SCOPE if in_formal_scope else ""))
        official_url = official_source_url(standard.id)
        self.standard_official_button.setVisible(official_url is not None)
        self.standard_official_button.setEnabled(official_url is not None)
        self.standard_official_button.setToolTip(
            official_source_platform_name(official_url) if official_url else NO_OFFICIAL_SOURCE_LABEL
        )
        self.standard_official_status.setText(NO_OFFICIAL_SOURCE_LABEL)
        self.standard_official_status.setVisible(official_url is None)
        declared_rows = details.rows if details else None
        show_limits = supported or is_industry_trial

        def limit_value(expression):
            if expression is None:
                return "—"
            return expression.value if expression.op == "constant" else "公式/条件"

        requirement_basis = details.basis if details and show_limits else ()
        headers = details.headers if details and details.headers else (product_header, *_FORMAL_REQUIREMENT_HEADERS[1:])
        trial_bases = details.row_basis if details and show_limits else ()
        rows = []
        if show_limits and declared_rows is not None:
            rows.extend(declared_rows)
        elif supported:
            for product in standard.products:
                for indicator in product.indicators:
                    base = indicator.base_thresholds or indicator.thresholds
                    limits = [limit_value(base.level_1), limit_value(base.level_2), limit_value(base.level_3)]
                    # 「适用条件/说明」不再出现在普通标准库里：条件与内部备注代码都不再展示。
                    values = [
                        product.name,
                        indicator.name,
                        indicator.unit,
                        *limits,
                    ]
                    rows.append(values)
        self.standard_requirements_notice.setText(requirements)
        self.standard_indicator_table.setColumnCount(len(headers))
        self.standard_indicator_table.setHorizontalHeaderLabels(headers)
        self.standard_indicator_table.setVisible(bool(rows))
        for detail_row, values in enumerate(rows):
            self.standard_indicator_table.insertRow(detail_row)
            for column, value in enumerate(values):
                self.standard_indicator_table.setItem(detail_row, column, table_item(value))
        if trial_bases:
            for detail_row, basis in enumerate(trial_bases):
                self.standard_indicator_table.item(detail_row, 0).setData(Qt.ItemDataRole.UserRole, basis)
            self.standard_indicator_table.setCurrentCell(0, 0)
            self._show_trial_indicator_basis()
        else:
            self.standard_requirements_basis.setText("\n".join(requirement_basis))
            self.standard_requirements_basis.setVisible(bool(requirement_basis))
        self.standard_indicator_table.resizeRowsToContents()
        self.standard_indicator_table.setFixedHeight(
            self.standard_indicator_table.horizontalHeader().sizeHint().height()
            + sum(self.standard_indicator_table.rowHeight(row) for row in range(self.standard_indicator_table.rowCount()))
            + 4
        )
        self.refresh_formal_evaluation_readiness()

    @staticmethod
    def _format_result_number(value: Decimal | None, places: int = 2) -> str:
        if value is None:
            return "—"
        if not value.is_zero() and abs(value.adjusted()) >= 15:
            return f"{value:.6E}"
        return f"{value:.{places}f}"

    def refresh_records(self) -> None:
        selected = self._selected_record_id()
        scroll = self.record_table.verticalScrollBar().value()
        try:
            result = self.context.application.query_evaluations(
                query=self.record_search.text(),
                status="" if self.record_status_filter.currentIndex() == 0 else self.record_status_filter.currentText(),
                page=self._record_page, page_size=20,
            )
        except Exception:
            _LOGGER.exception("对标记录查询失败")
            self.record_table.setRowCount(0)
            self.record_count_label.setText("记录读取失败")
            self.record_empty_action.hide()
            self._sync_record_actions()
            self.record_previous.setEnabled(False)
            self.record_next.setEnabled(False)
            self._records_dirty = True
            self._records_loaded = False
            return
        self._record_page = result.page
        self.record_table.setRowCount(0)
        for record in result.items:
            row = self.record_table.rowCount()
            self.record_table.insertRow(row)
            values = [record.organization or "未填写企业名称", record.period, record.standard, record.core_result, record.status,
                      format_local_datetime(record.created_at), ""]
            for column, value in enumerate(values):
                cell = table_item(value, align_right=column == 3)
                cell.setToolTip(str(value))
                cell.setData(Qt.ItemDataRole.UserRole, record.evaluation_id)
                if column == 4:
                    ink = RESULT_INK[result_tone(record.status)]
                    if record.status in {"记录损坏", "无法判定"}:
                        ink = RESULT_INK["exceeded"]
                    elif record.status == "不完整":
                        ink = RESULT_INK["third"]
                    cell.setForeground(QColor(ink))
                self.record_table.setItem(row, column, cell)
            button = QPushButton("查看")
            button.setAccessibleName(f"查看 {values[0]} {record.period} {record.standard}")
            button.clicked.connect(lambda _=False, rid=record.evaluation_id: self.view_record(rid))
            self.record_table.setCellWidget(row, 6, button)
            if record.evaluation_id == selected:
                self.record_table.selectRow(row)
        self.record_table.fit_columns()
        self._sync_record_actions()
        self.record_table.verticalScrollBar().setValue(scroll)
        pages = max(1, (result.total + result.page_size - 1) // result.page_size)
        filtered = bool(self.record_search.text() or self.record_status_filter.currentIndex())
        self.record_count_label.setText(f"共 {result.total} 条 · 第 {result.page} / {pages} 页" if result.total else "没有匹配的记录" if filtered else "暂无对标记录")
        self.record_empty_action.setText("清除筛选" if filtered else "新建对标")
        self.record_empty_action.setVisible(not result.total)
        self.refresh_formal_evaluation_readiness()
        self.record_previous.setEnabled(result.page > 1)
        self.record_next.setEnabled(result.page < pages)
        self._records_loaded = True
        self._records_dirty = False

    def mark_records_dirty(self) -> None:
        """记录列表已过期，但不一定现在就去读它。

        保存、删除、恢复只把列表标记为待刷新：用户正看着「评价记录」页时立即重建，
        否则等下次进入该页时再重建。这样全局刷新不会替一个从未打开过的页面读取
        200 条记录，而页面上显示的内容又不会过期。
        """
        self._records_dirty = True
        if self.pages.currentWidget() is self.page_widgets["records"]:
            self.refresh_records()

    def _sync_record_actions(self):
        selected = bool(self.record_table.selectedItems()) and self._selected_record_id() is not None
        self.record_delete_button.setEnabled(selected)

    def _selected_record_id(self) -> str | None:
        row = self.record_table.currentRow()
        cell = self.record_table.item(row, 0) if row >= 0 else None
        return cell.data(Qt.ItemDataRole.UserRole) if cell is not None else None

    def view_selected_record(self) -> None:
        evaluation_id = self._selected_record_id()
        if not evaluation_id:
            QMessageBox.warning(self, "未选择", "请选择一条对标记录。")
            return
        self.view_record(evaluation_id)

    def view_record(self, evaluation_id: str, *, ledger=None) -> None:
        self._return_ledger = ledger
        self.record_detail_page.back.setText("返回企业汇总台账" if ledger is not None else "返回对标记录")
        self._load_record_detail(evaluation_id, self.record_detail_page)
        self.navigate("record_detail")

    def _load_record_detail(self, evaluation_id, page):
        try:
            loaded = self.context.application.get_evaluation(evaluation_id)
        except StorageCorruptionError:
            _LOGGER.exception("保存记录损坏：%s", evaluation_id)
            page.show_error(evaluation_id, "记录损坏：保存数据无法读取。记录已保留，请联系技术支持。")
        except Exception:
            _LOGGER.exception("保存记录读取失败：%s", evaluation_id)
            page.show_error(evaluation_id, "记录读取失败，请返回列表后重试。")
        else:
            if loaded is None:
                page.show_error(evaluation_id, "该对标记录已被删除或不存在。")
            else:
                view = None
                reason = "该标准尚未开放 Word 报告。"
                standard_id = loaded[1].standard_id
                adapter = standard_adapter(standard_id)
                if adapter and adapter.report_filename:
                    try:
                        view = self.context.application.get_report_view(evaluation_id)
                        reason = ""
                    except (ValueError, LookupError) as exc:
                        reason = str(exc)
                    except Exception:
                        _LOGGER.exception("历史报告视图不可用：%s", evaluation_id)
                        reason = "保存的报告数据暂时无法读取，请重试。"
                try:
                    page.show_record(loaded, view, reason)
                except Exception:
                    _LOGGER.exception("保存记录展示失败：%s", evaluation_id)
                    page.show_error(evaluation_id, "记录展示失败，请返回列表后重试。")

    def open_evaluation_standard_source(self, evaluation_id: str) -> None:
        """打开该评价所依据标准的**官方来源页面**（普通界面不再打开本机 PDF）。"""

        try:
            loaded = self.context.application.get_evaluation(evaluation_id)
        except StorageCorruptionError as exc:
            QMessageBox.warning(self, RECORD_CORRUPTED_LABEL, str(exc))
            return
        if loaded is None:
            QMessageBox.warning(self, "记录不存在", "该评价记录已被删除或不存在。")
            return
        _request, result, _snapshot = loaded
        self.open_official_source(result.standard_id)

    def recalculate_selected_record(self) -> None:
        evaluation_id = self._selected_record_id()
        if not evaluation_id:
            QMessageBox.warning(self, "未选择", "请选择一条评价记录。")
            return
        try:
            loaded = self.context.application.get_evaluation(evaluation_id)
        except StorageCorruptionError as exc:
            QMessageBox.warning(self, RECORD_CORRUPTED_LABEL, str(exc))
            return
        if loaded is None:
            QMessageBox.warning(self, "记录不存在", "该评价记录已被删除或不存在。")
            return
        request, _result, snapshot = loaded
        # 未纳入正式评价范围的标准不能通过“基于此记录重新评价”绕开正式评价范围。
        if not supports_formal_evaluation(request.standard_id):
            QMessageBox.warning(
                self,
                FORMAL_EVALUATION_UNSUPPORTED_LABEL,
                f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，不能重新发起正式评价；原记录仍可查看。",
            )
            return
        current = self.context.application.get_standard_for_evaluation(request.standard_id, date.today())
        if current is None or not supports_formal_evaluation(current):
            QMessageBox.warning(self, "标准不可用", "当前没有可正式评价的适用标准，原记录仍可查看。")
            return
        if (current.version, current.rule_revision) != (snapshot.version, snapshot.rule_revision):
            QMessageBox.information(
                self, "规则版本变化",
                f"原记录使用标准版本 {snapshot.version}、规则修订 {snapshot.rule_revision}；"
                f"本次重新评价将按当前适用的标准版本 {current.version}、规则修订 {current.rule_revision} 进行。"
                "原记录不会被修改。",
            )
        if not self.drafts.flush():
            QMessageBox.warning(self, "草稿保存失败", "请先检查数据目录权限，再加载历史记录。")
            return
        if self.evaluation.prepare_recalculation(request):
            editor = self.evaluation_editor()
            self.drafts.active.pop(editor, None)
            self.drafts.pending.discard(editor)
            self.navigate("evaluation")

    def export_selected_record(self) -> None:
        """导出所选记录的 Excel 能力（保留）。

        本轮只按 Owner 要求移除了「评价记录」页上的普通界面按钮；导出本身仍由
        :meth:`ApplicationFacade.export_evaluation` 提供，程序化入口保持不变。
        """

        evaluation_id = self._selected_record_id()
        if not evaluation_id:
            QMessageBox.warning(self, "未选择", "请选择一条评价记录。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出Excel", "能耗对标报告.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            self.context.application.export_evaluation(evaluation_id, Path(path))
            QMessageBox.information(self, "导出成功", path)
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", _friendly_error(exc, "导出Excel"))

    def export_word_record(self, evaluation_id: str) -> None:
        loaded = self.context.application.get_evaluation(evaluation_id)
        adapter = standard_adapter(loaded[1].standard_id) if loaded else None
        filename = (
            adapter.report_filename if adapter and adapter.report_filename else "单位产品能耗对标报告.docx"
        )
        if loaded:
            request, result, _ = loaded
            filename = report_filename(report_number(evaluation_id), request.organization_name,
                                       result.standard_number, saved_period(request))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出Word报告", filename, "Word文档 (*.docx)"
        )
        if not path:
            return
        try:
            self.context.application.export_word_report(evaluation_id, Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", _friendly_error(exc, "导出Word报告"))
            return
        QMessageBox.information(self, "导出完成", path)

    def delete_selected_record(self) -> None:
        evaluation_id = self._selected_record_id()
        if not evaluation_id:
            return
        row = self.record_table.currentRow()
        organization, period, standard, created = (
            self.record_table.item(row, column).text() for column in (0, 1, 2, 5)
        )
        if QMessageBox.question(self, "确认删除", f"删除“{organization}”的这条对标记录？\n{standard} · {period}\n评价时间：{created}\n删除后可从回收站恢复。原始追溯数据会保留。", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.context.application.delete_evaluation(evaluation_id)
        if self.last_result_id == evaluation_id:
            self.evaluation.last_result_id = None
            self.evaluation_editor().invalidate()
        self.refresh_home()
        self.mark_records_dirty()

    def restore_deleted_record(self):
        from PySide6.QtWidgets import QInputDialog

        try:
            records = self.context.application.deleted_evaluations()
            if not records:
                QMessageBox.information(self, "回收站", "暂无已删除的正式对标记录。")
                return
            labels = {f"{index} · {r.organization} · {r.period} · {r.standard} · {format_local_datetime(r.created_at)}":
                      r.evaluation_id for index, r in enumerate(records, 1)}
            label, ok = QInputDialog.getItem(self, "回收站", "选择要恢复的对标记录", list(labels), 0, False)
            if ok:
                if not self.context.application.restore_evaluation(labels[label]):
                    QMessageBox.warning(self, "无法恢复", "记录已被恢复或不存在，请刷新。")
                    return
                self.mark_records_dirty()
                self.refresh_home()
                self.view_record(labels[label])
        except Exception as exc:
            QMessageBox.warning(self, "恢复记录失败", _friendly_error(exc, "恢复记录"))

    def create_migration(self):
        path, _ = QFileDialog.getSaveFileName(self, "备份全部业务数据", f"业务迁移-{date.today():%Y%m%d}.uebackup",
                                              "UEBench备份 (*.uebackup)")
        if not path:
            return
        if not self.drafts.flush():
            QMessageBox.warning(self, "创建失败", "草稿未能保存，请检查数据目录。")
            return
        try:
            self.context.application.create_migration(Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "备份失败", _backup_failure_message(exc))
            return
        QMessageBox.information(self, "迁移包已保存", "包含数据库、已归集试算及录入草稿。请另存未归集的外部文件，退出软件后复制批次文件 batch-roster.json。")

    def create_backup(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "创建备份", f"uebench-{date.today():%Y%m%d}.uebackup", "UEBench备份 (*.uebackup)")
        if not path:
            return
        try:
            self.context.application.create_backup(Path(path))
        except Exception as exc:
            # 技术详情（异常类型 / errno / 路径）只进日志；用户必须看到明确的
            # 中文失败提示，且失败绝不显示“备份完成”，异常也不得传播成未处理。
            _LOGGER.exception("创建备份失败：%s", path)
            QMessageBox.critical(self, "备份失败", _backup_failure_message(exc))
            return
        QMessageBox.information(
            self, "备份完成", f"数据库备份已保存到：{path}\n"
            "备份包含标准库、导入文件和日志，不含试算和录入草稿。\n"
            "换机请选择“备份全部业务数据”。未归集的记录请另行复制项目的试算 JSON 文件。两种备份均需另存批次文件 batch-roster.json。"
        )

    def restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "恢复备份", "", "UEBench备份 (*.uebackup)")
        if not path:
            return
        if QMessageBox.question(
            self, "确认恢复", "恢复将替换当前数据库，并先自动创建恢复前备份。自动备份仅含数据库。\n"
            "普通备份中的标准库、导入文件和日志会覆盖本机同名文件。迁移包内的试算和草稿将合并到本机。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            if not self.drafts.flush():
                QMessageBox.warning(self, "恢复取消", "请先保存当前草稿。")
                return
            self.context.application.restore_backup(Path(path))
            self.drafts.refresh()
            self.refresh_all()
            readiness = self.context.application.formal_evaluation_block_message()
            if readiness:
                QMessageBox.warning(self, "数据已恢复", f"数据已恢复。{readiness}")
            else:
                QMessageBox.information(self, "恢复完成", "数据已恢复。")
        except Exception as exc:
            _LOGGER.exception("恢复备份失败：%s", path)
            QMessageBox.critical(self, "恢复失败", _restore_failure_message(exc))

    # ------------------------------------------------------------------
    # 关于 / 诊断信息（只读）
    # ------------------------------------------------------------------

    def build_identity(self):
        """返回当前构建身份；未嵌入时返回占位身份（不抛异常）。"""
        return load_build_identity()

    def _gb29446_rule_revision_text(self) -> str:
        try:
            standard = self.context.application.get_standard(GB29446_STANDARD_ID)
        except Exception:
            return "未知（无法读取标准库）"
        if standard is None:
            return f"未安装 {GB29446_STANDARD_ID}"
        return str(standard.rule_revision)

    def _installed_package_text(self) -> tuple[str, str, str]:
        """返回仅供诊断信息使用的完整标准库身份。"""
        try:
            history = list(self.context.application.list_package_history(1))
        except Exception:
            history = []
        if history:
            latest = history[0]
            return (str(latest.package_id), str(latest.data_version), str(latest.package_sha256))
        try:
            has_service = bool(self.context.application.has_package_service())
        except Exception:
            has_service = False
        placeholder = "未安装" if has_service else "服务不可用"
        return (placeholder, placeholder, placeholder)

    def _diagnostics_facts(self) -> DiagnosticsFacts:
        """Collect the read-only diagnostic facts from the application context."""
        identity = load_build_identity()
        installed_id, installed_version, installed_sha256 = self._installed_package_text()
        try:
            revision = self.context.application.database_revision()
        except Exception:
            revision = None
        return DiagnosticsFacts(
            product_version=__version__,
            data_directory=str(self.context.data_directory),
            db_schema_revision=(
                str(revision) if revision else "未知（数据库未写入 Alembic 版本标记）"
            ),
            gb29446_rule_revision=self._gb29446_rule_revision_text(),
            bundled_package_id=identity.standard_package_id,
            bundled_package_data_version=identity.standard_data_version,
            installed_package_id=installed_id,
            installed_package_data_version=installed_version,
            installed_package_sha256=installed_sha256,
        )

    def diagnostics_report(self) -> str:
        """可复制的纯文本诊断信息（不含私钥或任何凭据内容）。"""
        return render_diagnostics(
            load_build_identity(),
            self._diagnostics_facts(),
            reconciliation_facts(self._package_reconciliation_outcome()),
        )

    # -- 最近一次启动/恢复后的标准库对账（仅供高级诊断） -------------------

    def _package_reconciliation_outcome(self):
        """最近一次启动标准包对账结果；组合根未记录或旧版门面不支持时返回 ``None``。"""

        getter = getattr(self.context.application, "last_package_reconciliation", None)
        if getter is None:
            return None
        try:
            return getter()
        except Exception:
            return None

    def _copy_diagnostics(self, text: str) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

    def copy_diagnostics(self) -> None:
        self._copy_diagnostics(self.diagnostics_report())
        QMessageBox.information(self, "诊断信息", "诊断信息已复制到剪贴板。")

    def show_diagnostics(self) -> None:
        """Open the read-only 关于 / 诊断信息 dialog."""
        text = self.diagnostics_report()
        dialog = QDialog(self)
        dialog.setWindowTitle("关于 / 诊断信息")
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        content = QTextEdit()
        content.setObjectName("diagnostics_content")
        if current_trial_build().kind == "source":
            layout.addWidget(QLabel("当前从源码运行。诊断中的构建身份属于打包程序；源码运行可能没有这些字段。"))
        content.setReadOnly(True)
        content.setPlainText(text)
        content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(content, 1)
        buttons = QHBoxLayout()
        copy = QPushButton("复制到剪贴板")
        copy.clicked.connect(lambda: self._copy_diagnostics(text))
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        buttons.addWidget(copy)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.diagnostics_dialog = dialog
        self.diagnostics_content = content
        dialog.open()

    # ------------------------------------------------------------------
    # 官方来源（ECQ-RS05 §四）：普通界面只打开已登记的官方页面
    # ------------------------------------------------------------------

    def open_official_source(self, standard_id: str | None) -> bool:
        """打开 ``standard_id`` 已登记的官方标准来源页面。

        这是普通界面唯一的“查看标准原文”实现：地址只来自
        :func:`uebench.application.official_sources.official_source_url`，不做任何
        运行时检索、拼接或猜测，也**不打开本机 PDF**。未登记地址时如实拒绝并提示
        :data:`NO_OFFICIAL_SOURCE_LABEL`。
        """

        url = official_source_url(standard_id) if standard_id else None
        if url is None:
            QMessageBox.information(
                self,
                "官方来源",
                f"{NO_OFFICIAL_SOURCE_LABEL}。可在{OFFICIAL_SOURCE_PLATFORM_NAME}"
                f"（{OFFICIAL_SOURCE_PLATFORM_HOME}）自行检索该标准。",
            )
            return False
        try:
            with external_browser_environment():
                requested = bool(QDesktopServices.openUrl(QUrl(url)))
        except Exception:
            _LOGGER.exception("官方页面打开请求失败")
            requested = False
        if getattr(self, "official_source_dialog", None):
            self.official_source_dialog.close()
        self.official_source_dialog = OfficialSourceDialog(url, requested, self)
        self.official_source_dialog.open()
        return requested

    def open_selected_standard(self) -> None:
        """标准库：打开所选标准的官方来源页面（不再打开本机 PDF）。"""

        standard_id = self._selected_library_standard_id()
        if standard_id is None:
            QMessageBox.warning(self, "未选择", "请先在标准库中选择一个标准。")
            return
        self.open_official_source(standard_id)


    # ------------------------------------------------------------------
    # 从标准库进入「新建评价」（ECQ-RS05 §六/§七）
    # ------------------------------------------------------------------

    def start_formal_evaluation(self) -> None:
        """首页「开始正式评价」：进入新建评价并选中正式评价范围内的标准。"""

        self.evaluation.start_formal_evaluation()

    def start_evaluation_for_selected_standard(self) -> None:
        """标准库「用该标准新建评价」：只有正式评价范围内的标准可用。"""

        standard_id = self._selected_library_standard_id()
        if standard_id is None:
            QMessageBox.warning(self, "未选择", "请先在标准库中选择一个标准。")
            return
        self.open_evaluation_for_standard(standard_id)

    def open_evaluation_for_standard(self, standard_id: str | None) -> bool:
        return self.evaluation.open_for_standard(standard_id)

    def _track_draft(self, editor):
        self._unsaved_editors.add(editor)
        self.drafts.changed(editor)

    def _finish_draft(self, editor):
        self._unsaved_editors.discard(editor)
        self.drafts.finish(editor)

    def _evaluation_saved(self) -> None:
        self.mark_records_dirty()
        self.refresh_home()

    def _bind_evaluation_widgets(self) -> None:
        # 入口测试和现有桌面调用方仍可取得原控件。控件由 EvaluationPage 持有。
        page = self.evaluation.page
        self.calculate_button = page.calculate_button
        self.calculation_save_notice = page.calculation_save_notice
        self.detail_mode_button = page.detail_mode_button
        self.direct_mode_button = page.direct_mode_button
        self.energy_table = page.energy_table
        self.eval_date = page.eval_date
        self.eval_inputs = page.eval_inputs
        self.eval_mode = page.eval_mode
        self.eval_notes = page.eval_notes
        self.eval_official_status = page.eval_official_status
        self.eval_organization = page.eval_organization
        self.eval_product = page.eval_product
        self.eval_project = page.eval_project
        self.eval_results = page.eval_results
        self.eval_standard = page.eval_standard
        self.eval_standard_choice_group = page.eval_standard_choice_group
        self.eval_standard_choices = page.eval_standard_choices
        self.eval_standard_choices_layout = page.eval_standard_choices_layout
        self.eval_standard_open = page.eval_standard_open
        self.eval_standard_status = page.eval_standard_status
        self.eval_standard_summary = page.eval_standard_summary
        self.eval_summary = page.eval_summary
        self.eval_support_label = page.eval_support_label
        self.evaluation_readiness_notice = page.evaluation_readiness_notice
        self.evaluation_scroll = page.evaluation_scroll
        self.generic_form_container = page.generic_form_container
        self.generic_result_section = page.generic_result_section
        self.input_controls_container = page.input_controls_container
        self.input_hint = page.input_hint
        self.input_tabs = page.input_tabs
        self.production_table = page.production_table
        self.recalculate_menu = page.recalculate_menu
        self.selection_container = page.selection_container
        self.selection_form = page.selection_form

    @property
    def current_standard(self) -> StandardDefinition | None:
        return self.evaluation.current_standard

    @current_standard.setter
    def current_standard(self, standard: StandardDefinition | None) -> None:
        self.evaluation.current_standard = standard

    @property
    def last_result_id(self) -> str | None:
        return self.evaluation.last_result_id

    @property
    def _evaluation_preferences(self) -> QSettings:
        return self.evaluation._evaluation_preferences

    @property
    def _calculate_evaluation(self):
        return self.evaluation._calculate_evaluation

    @_calculate_evaluation.setter
    def _calculate_evaluation(self, calculate):
        self.evaluation._calculate_evaluation = calculate

    def evaluation_editor(self, standard_id: str | None = None):
        return self.evaluation.evaluation_editor(standard_id)

    def calculate_evaluation(self, request: EvaluationRequest | None = None, checked: bool = False) -> None:
        self.evaluation.calculate_evaluation(request)

    def refresh_standard_combo(self) -> None:
        self.evaluation.refresh_standard_combo()

    def open_selected_standard_for_evaluation(self) -> None:
        self.evaluation.open_selected_standard_source()

    def _collect_request(self) -> EvaluationRequest:
        return self.evaluation._collect_request()

    def _load_request_into_form(self, request: EvaluationRequest) -> bool:
        return self.evaluation._load_request_into_form(request)

    def _refresh_input_table(self) -> None:
        self.evaluation._refresh_input_table()

    def _selected_product(self):
        return self.evaluation._selected_product()

    def _selection_mode(self) -> StandardSelectionMode:
        return self.evaluation._selection_mode()

    def _standard_changed(self) -> None:
        self.evaluation._standard_changed()

    @property
    def selection_widgets(self) -> list[tuple[SelectionLevel, QComboBox]]:
        return self.evaluation.page.selection_widgets


def create_main_window(context: DesktopServices) -> MainWindow:
    return MainWindow(context)
