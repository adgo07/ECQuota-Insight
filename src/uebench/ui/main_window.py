from __future__ import annotations

import logging
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4
from zipfile import BadZipFile

_LOGGER = logging.getLogger(__name__)

from PySide6.QtCore import QDate, Qt, QUrl, QSize, QTimer, QSettings, QSignalBlocker
from PySide6.QtGui import QDesktopServices, QIcon, QColor, QKeySequence, QShortcut, QTextDocument
from .brand import BrandLabel
from .window_placement import WindowPlacement
from .responsive_page import ResponsivePage
from .message_box import ChineseMessageButtons
from .record_table import RecordTable, StandardTable, HomeRecentTable
from .standard_ui import evaluation_editors, standard_adapter
from .official_source_dialog import OfficialSourceDialog
from .external_browser import external_browser_environment
from .message_box_text import install_chinese_message_box_buttons
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from uebench.bootstrap import AppContext

from uebench import __version__
from uebench.application.backup_errors import BackupValidationError, RestoreSafetyError
from uebench.application.build_identity import (
    DiagnosticsFacts,
    load_build_identity,
    reconciliation_facts,
    render_diagnostics,
)
from uebench.application.evaluation_support import (
    FORMAL_EVALUATION_UNSUPPORTED_LABEL,
    filter_formally_evaluable,
    standard_confirmation_message,
    supports_formal_evaluation,
)
from uebench.application.industry_benchmark import TRIAL_USE_NOTE, edition_replacement_notice
from uebench.application.benchmark_display import RESULT_INK, result_tone
from uebench.application.gb29446 import (
    GB29446_STANDARD_ID, period_year, valid_period_year,
)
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
from uebench.application.reporting import saved_period
from uebench.bundled_resources import locate_user_manual
from uebench.domain.models import (
    EnergyLine,
    EvaluationRequest,
    DataType,
    GRADE_LABELS,
    Grade,
    InputMode,
    InputValue,
    RECORD_CORRUPTED_LABEL,
    SelectionLevel,
    StandardSelectionMode,
    ProductionLine,
    StandardDefinition,
    StorageCorruptionError,
)
from uebench.ui.presentation import (
    format_local_date, format_local_datetime, software_support_text,
    standard_definition_source_text, standard_status_text,
)
from uebench.ui.settings_page import SettingsPage
from uebench.ui.standard_editors import EvaluationEditor
from uebench.ui.design_tokens import APP_STYLE
from uebench.ui.task_card import TaskCard, TaskCardGrid
from uebench.ui.record_detail import RecordDetailPage


_NO_FORMAL_STANDARD = "本机标准库中没有已纳入正式评价范围的标准，请安装完整的新版本。"
_TRIAL_LIBRARY_TITLE = "行业指标试算"
_TRIAL_NOTICE = TRIAL_USE_NOTE
_LIBRARY_SCOPE = "本软件覆盖国家标准规定的单位产品能耗限额。设备能效（如 GB 47834—2026）及碳排放标准超出评价范围。"
_FORMAL_REQUIREMENT_HEADERS = ("产品类型", "指标", "单位", "1级上限", "2级上限", "3级上限")


def _item(value, *, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem("" if value is None else str(value))
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def _friendly_error(exc: Exception, operation: str) -> str:
    """Keep error dialogs understandable and Chinese even for library errors."""
    detail = str(exc).strip()
    if detail and any("\u4e00" <= char <= "\u9fff" for char in detail):
        return f"{operation}：{detail}"
    return f"{operation}失败，请检查输入数据、单位和适用条件后重试。"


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
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        install_chinese_message_box_buttons()
        self.context = context
        self.current_standard: StandardDefinition | None = None
        self.last_result_id: str | None = None
        self._evaluation_editors = evaluation_editors()
        self._evaluation_preferences = QSettings(str(context.paths.root / "preferences.ini"), QSettings.Format.IniFormat)
        self._unvisited_editors = set(self._evaluation_editors.values())
        previous_year = self._evaluation_preferences.value("evaluation/statistics_year", "", type=str)
        if valid_period_year(previous_year):
            for editor in self._evaluation_editors.values():
                with QSignalBlocker(editor.year_input):
                    editor.year_input.setText(previous_year)
        self.batch_roster = None
        #: ECQ-RS05 M3：「评价记录」只在首次进入时加载（或在被标记为待刷新后重进时
        #: 加载）。全局刷新只把它标记为脏，绝不为用户从未打开过的页面读取 200 条记录。
        self._records_loaded = False
        self._records_dirty = True
        self.setWindowTitle("单位产品能耗限额评价软件")
        self._placement = WindowPlacement(self, context.paths.root)
        self._message_buttons = ChineseMessageButtons(self)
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

        page_builders = [
            ("home", self._build_home),
            ("standards", self._build_standards),
            ("evaluation", self._build_evaluation),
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
        self.record_detail_page.back_requested.connect(lambda: self.navigate("records"))
        self.record_detail_page.export_requested.connect(self.export_word_record)
        self.record_detail_page.source_requested.connect(self.open_official_source)
        self.page_widgets["record_detail"] = self.record_detail_page
        self.pages.addWidget(self.record_detail_page)
        for key, title, icon_name in (
            ("home", "首页", "home"),
            ("standards", "标准库", "standards"),
            ("evaluation", "新建对标", "new"),
            ("records", "对标记录", "records"),
        ):
            item = QListWidgetItem(self._icon(icon_name), title)
            item.setData(Qt.ItemDataRole.UserRole, key)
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
        self._placement.save()
        super().closeEvent(event)

    def navigate(self, key: str, *, trials_only: bool = False) -> None:
        if key not in self.page_widgets:
            return
        if key == "settings":
            if self.pages.currentWidget() is not self.page_widgets["settings"]:
                self._settings_from_home = self.pages.currentWidget() is self.page_widgets["home"]
        if key == "evaluation":
            self._unvisited_editors.discard(self.evaluation_editor())
        self.pages.setCurrentWidget(self.page_widgets[key])
        self.sidebar.setVisible(key != "home" and not (key == "settings" and self._settings_from_home))
        self.settings_page.home_button.setVisible(key == "settings" and self._settings_from_home)
        context_key = "standards" if key == "standard_detail" else "records" if key == "record_detail" else key
        self.navigation.blockSignals(True)
        self.navigation.setCurrentRow(-1)
        for row in range(self.navigation.count()):
            if self.navigation.item(row).data(Qt.ItemDataRole.UserRole) == context_key:
                self.navigation.setCurrentRow(row)
                break
        self.navigation.blockSignals(False)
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

    def _page(self, title: str, label: QLabel | None = None) -> tuple[QWidget, QVBoxLayout]:
        page = ResponsivePage()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        label = label if label is not None else QLabel(title)
        label.setWordWrap(True)
        label.setProperty("class", "pageTitle")
        layout.addWidget(label)
        return page, layout

    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setProperty("class", "card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        return frame, layout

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
        batch, batch_layout = self._card()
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
        card, card_layout = self._card()
        row = QHBoxLayout()
        heading = QLabel("最近正式对标")
        heading.setProperty("class", "sectionTitle")
        row.addWidget(heading, 1)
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
        self._configure_table(self.home_recent)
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
        page, layout = self._page("标准库", self.standard_library_title)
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
        self.standard_search.textChanged.connect(self.refresh_standards)
        self.standard_status_filter = QComboBox()
        self.standard_status_filter.addItems(["全部标准状态", "当前有效", "尚未实施", "历史/已替代", "待确认"])
        self.standard_status_filter.currentIndexChanged.connect(self.refresh_standards)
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
        self._configure_table(self.standard_table)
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
        layout.addWidget(self.standard_count_label)
        self.standard_clear_filters = QPushButton("清除筛选")
        self.standard_clear_filters.clicked.connect(self._clear_standard_filters)
        self.standard_clear_filters.hide()
        layout.addWidget(self.standard_clear_filters, 0, Qt.AlignmentFlag.AlignLeft)
        return page

    def _build_standard_detail(self) -> QWidget:
        self.standard_detail_title = QLabel("标准详情")
        page, layout = self._page("标准详情", self.standard_detail_title)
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
        self._configure_table(self.standard_indicator_table)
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
            card, body = self._card()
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
        if self._selected_library_standard_id() is None:
            return
        self.refresh_standard_detail()
        self.standard_detail_scroll.verticalScrollBar().setValue(0)
        self.navigate("standard_detail")

    def _build_evaluation(self) -> QWidget:
        page, page_layout = self._page("新建对标")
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
        self.eval_standard_open.clicked.connect(self.open_selected_standard_for_evaluation)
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

        form_card, form_layout = self._card()
        # ECQ-RS05 M2 §四：普通用户不再选择“当前 / 历史 / 未来”版本范围。
        # 0.2.0 只有正式支持的当前标准，新建评价只列出正式可评价的标准；
        # “评价记录”里的历史记录查看不受影响（它读的是已保存的请求与结果快照）。
        self.eval_standard = QComboBox()
        self.eval_standard.setEditable(True)
        self.eval_standard.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.eval_standard.setAccessibleName("对标标准")
        self.eval_standard.setPlaceholderText("选择对标标准")
        # 下拉框必须能完整显示“标准编号 + 标准名称”，否则用户无法确认自己选的是哪一项。
        self.eval_standard.setMinimumWidth(420)
        self.eval_standard.setMinimumContentsLength(34)
        self.eval_standard.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        completer = self.eval_standard.completer()
        if completer is not None:
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.eval_standard.currentIndexChanged.connect(self._standard_changed)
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
        self.eval_product.currentIndexChanged.connect(self._product_changed)
        self.eval_product.setVisible(False)
        self.selection_container = QWidget()
        self.selection_form = QFormLayout(self.selection_container)
        self.selection_form.setContentsMargins(0, 0, 0, 0)
        self.selection_form.setSpacing(6)
        self.selection_widgets: list[tuple[SelectionLevel, QComboBox]] = []
        self.eval_mode = QComboBox()
        self.eval_mode.addItem("直接录入实际值", InputMode.DIRECT.value)
        self.eval_mode.addItem("能源与产量明细计算", InputMode.DETAIL.value)
        self.eval_mode.currentIndexChanged.connect(self._refresh_input_table)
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
        # 「备注」不再出现在普通界面上；控件保留为**不进入任何布局**的内部承载，
        # 历史记录的 notes 才能继续原样载入与保存（见 _load_request_into_form）。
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
        for editor in self._evaluation_editors.values():
            editor.scroll = scroll
            form_layout.addWidget(editor.form)
            editor.form.changed.connect(lambda linked=editor: self._editor_inputs_changed(linked))
            editor.view_record.clicked.connect(
                lambda _checked=False, linked=editor: self.view_record(linked.saved_id) if linked.saved_id else None
            )
            editor.export_word.clicked.connect(
                lambda _checked=False, linked=editor: self.export_word_record(linked.saved_id) if linked.saved_id else None
            )
        layout.addWidget(form_card)

        self.input_controls_container = QWidget()
        input_controls_layout = QVBoxLayout(self.input_controls_container)
        input_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.input_tabs = QTabWidget()
        self.eval_inputs = QTableWidget(0, 5)
        self.eval_inputs.setHorizontalHeaderLabels(["键", "名称", "值", "单位", "说明"])
        self._configure_table(self.eval_inputs, editable=True)
        self.energy_table = QTableWidget(0, 10)
        self.energy_table.setHorizontalHeaderLabels(["行ID", "能源名称", "分类键", "方向", "实物量", "单位", "折标系数", "系数单位", "分摊比例", "备注"])
        self._configure_table(self.energy_table, editable=True)
        self.production_table = QTableWidget(0, 8)
        self.production_table.setHorizontalHeaderLabels(["行ID", "产品名称", "分类键", "产量", "单位", "折算系数", "合格", "备注"])
        self._configure_table(self.production_table, editable=True)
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
        self.direct_mode_button.clicked.connect(lambda: self._set_input_mode(InputMode.DIRECT))
        self.detail_mode_button.clicked.connect(lambda: self._set_input_mode(InputMode.DETAIL))
        buttons.addWidget(mode_label)
        buttons.addWidget(self.direct_mode_button)
        buttons.addWidget(self.detail_mode_button)
        add_energy = QPushButton("新增能源行")
        add_energy.clicked.connect(lambda: self._append_blank_row(self.energy_table, [str(uuid4())[:8], "", "", "input", "", "", "", "", "1", ""]))
        add_product = QPushButton("新增产量行")
        add_product.clicked.connect(lambda: self._append_blank_row(self.production_table, [str(uuid4())[:8], "", "", "", "t", "1", "是", ""]))
        calculate = QPushButton("计算并判级")
        calculate.setProperty("role", "primary")
        self.calculate_button = calculate
        # clicked 会传 checked(bool)；用无参 lambda 接线，避免它落进 request 参数。
        calculate.clicked.connect(lambda: self.calculate_evaluation())
        self.recalculate_menu = QMenu(calculate)
        self.recalculate_menu.addAction("重新计算并生成新记录", lambda: self.calculate_evaluation())
        buttons.addWidget(add_energy)
        buttons.addWidget(add_product)
        input_controls_layout.addLayout(buttons)
        layout.addWidget(self.input_controls_container)
        action_row = QHBoxLayout()
        self.calculation_save_notice = QLabel()
        self.calculation_save_notice.setWordWrap(True)
        action_row.addWidget(self.calculation_save_notice)
        action_row.addStretch()
        action_row.addWidget(calculate)
        layout.addLayout(action_row)
        for editor in self._evaluation_editors.values():
            if editor.result_section is not None:
                layout.addWidget(editor.result_section)

        self.generic_result_section, generic_result_layout = self._card()
        generic_result_layout.addWidget(QLabel("评价结果"))
        self.eval_results = QTableWidget(0, 14)
        self.eval_results.setHorizontalHeaderLabels(
            ["指标", "实际值", "单位", "1级基础", "2级基础", "3级基础", "1级修正", "2级修正", "3级修正", "判定", "警告", "依据页码", "条款/表号", "来源"]
        )
        self._configure_table(self.eval_results)
        self.eval_results.setMinimumHeight(220)
        self.eval_summary = QLabel("等级汇总：尚未计算")
        generic_result_layout.addWidget(self.eval_summary)
        generic_result_layout.addWidget(self.eval_results, 1)
        layout.addWidget(self.generic_result_section, 1)

        self.evaluation_scroll = scroll
        self.eval_standard.setEditable(False)
        self.eval_standard.setEnabled(False)
        self._sync_mode_buttons()
        return page

    def _build_records(self) -> QWidget:
        page, layout = self._page("正式对标记录")
        self._record_page = 1
        controls = QHBoxLayout()
        self.record_search = QLineEdit()
        self.record_search.setPlaceholderText("搜索全部记录的企业、标准或历史业务文本")
        self.record_search.setAccessibleName("搜索正式对标记录")
        self.record_search.setClearButtonEnabled(True)
        self.record_status_filter = QComboBox()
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
        actions.addWidget(QLabel("按企业名单核对正式与试算结果，导出汇总表。"))
        actions.addStretch()
        actions.addWidget(delete)
        layout.addLayout(actions)
        self.record_table = RecordTable(0, 7)
        self.record_table.setHorizontalHeaderLabels(["企业名称", "统计期", "标准", "核心结果", "结果状态", "评价时间", "操作"])
        self._configure_table(self.record_table)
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
                dialog = ResultDialog(read_trial(row), self.context.word_report_writer, workbench)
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
                dialog = adapter.trial_dialog(standard, self.context.word_report_writer, workbench)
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
            data_directory=str(self.context.paths.root),
            parent=self,
        )
        self.settings_page.home_button.clicked.connect(lambda: self.navigate("home"))
        self.settings_page.create_backup_requested.connect(self.create_backup)
        self.settings_page.restore_backup_requested.connect(self.restore_backup)
        self.settings_page.open_data_directory_requested.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.context.paths.root)))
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

    @staticmethod
    def _configure_table(table: QTableWidget, *, editable: bool = False) -> None:
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(48)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        if not editable:
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

    @staticmethod
    def _append_blank_row(table: QTableWidget, values: list[str]) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for column, value in enumerate(values):
            table.setItem(row, column, _item(value))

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
        self.refresh_standard_combo()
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
        if message is None and self.current_standard is None:
            message = _NO_FORMAL_STANDARD
        can_start = message is None
        if hasattr(self, "home_compatibility_notice"):
            self.home_compatibility_notice.setText(message or "")
            self.home_compatibility_notice.setVisible(message is not None)
            self.home_start_evaluation.setEnabled(can_start)
            self.home_empty_start.setEnabled(can_start)
            if hasattr(self, "record_empty_action"):
                clearing_filters = bool(self.record_search.text() or self.record_status_filter.currentIndex())
                self.record_empty_action.setEnabled(clearing_filters or can_start)
        if hasattr(self, "evaluation_readiness_notice"):
            self.evaluation_readiness_notice.setText(message or "")
            self.evaluation_readiness_notice.setVisible(message is not None)
        for button in (self.standard_evaluate_button, self.standard_library_evaluate_button):
            supported = bool(button.property("formalSupport"))
            button.setEnabled(can_start and supported)
            button.setToolTip(message if supported and message else "")
        if hasattr(self, "calculate_button"):
            editor = self.evaluation_editor()
            editor_ready = editor is None or (
                editor.check_ready(self.current_standard) and (editor.saved_id is None or editor.repeat_after_save)
            )
            self.calculate_button.setEnabled(
                can_start and editor_ready and not getattr(self, "_calculating", False)
            )
            self._sync_evaluation_actions()

    def _sync_evaluation_actions(self) -> None:
        """保存后的主要动作是查看；重算仍调用原正式用例，明确生成新记录。"""
        busy = getattr(self, "_calculating", False)
        editor = self.evaluation_editor()
        if editor is not None:
            saved = editor.saved_id is not None
            self.calculation_save_notice.setVisible(not saved)
            self.calculation_save_notice.setText(editor.save_notice)
            label = editor.calculate_label_after_save if saved else editor.calculate_label
        else:
            saved = False
            self.calculation_save_notice.setText(EvaluationEditor.save_notice)
            self.calculation_save_notice.setVisible(self.current_standard is not None)
            label = "计算并判级"
        repeat = saved and editor.repeat_after_save
        self.calculate_button.setMenu(self.recalculate_menu if repeat else None)
        if repeat:
            label = "更多操作"
        role = "secondary" if saved else "primary"
        self.calculate_button.setText("正在计算…" if busy else label)
        if self.calculate_button.property("role") != role:
            self.calculate_button.setProperty("role", role)
            self.calculate_button.style().unpolish(self.calculate_button)
            self.calculate_button.style().polish(self.calculate_button)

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
                        core = f"{self._format_result_number(item.actual_value)} {item.unit} · {GRADE_LABELS[item.grade]}"
                except Exception:
                    core = "结果暂不可读"
            values = [
                record.organization_name or "未填写企业名称", period,
                record.standard_number, core, format_local_datetime(record.created_at), "查看",
            ]
            for column, value in enumerate(values):
                cell = _item(value)
                cell.setData(Qt.ItemDataRole.UserRole, record.evaluation_id)
                self.home_recent.setItem(row, column, cell)
            view_button = QPushButton("查看")
            view_button.clicked.connect(lambda _=False, rid=record.evaluation_id: self._open_home_record(rid))
            self.home_recent.setCellWidget(row, 5, view_button)
        self.home_recent.fit_columns()

    def refresh_standards(self) -> None:
        try:
            self._refresh_standards_data()
            self.standard_retry.setVisible(not self.standard_table.rowCount() and not (self.standard_search.text() or self.standard_status_filter.currentIndex()))
        except Exception:
            _LOGGER.exception("标准目录读取失败")
            self.standard_table.setRowCount(0)
            self.standard_count_label.setText("标准目录读取失败")
            self.standard_clear_filters.hide()
            self.standard_retry.show()
            self.refresh_standard_detail()

    def _refresh_standards_data(self) -> None:
        query = self.standard_search.text().strip().lower() if hasattr(self, "standard_search") else ""
        application = self.context.application
        standards = application.list_library_standards()
        self._library_origins = application.list_library_installed_origins()
        today = date.today()
        selected_status = self.standard_status_filter.currentText()
        self.standard_table.setRowCount(0)
        for standard in standards:
            if self._trial_library:
                adapter = standard_adapter(standard.id)
                if adapter is None or adapter.trial_dialog is None or supports_formal_evaluation(standard.id):
                    continue
            haystack = f"{standard.number} {standard.title} {standard_scope_line(standard.id)} {' '.join(p.name for p in standard.products)}".lower()
            if query and query not in haystack:
                continue
            status = standard_status_text(standard, today)
            if selected_status == "历史/已替代":
                if status not in {"已替代", "已废止"}:
                    continue
            elif selected_status != "全部标准状态" and selected_status != status:
                continue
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
                item = _item(value)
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
        # 只读取被选中的那一个标准：原本为了取一条而重建整个标准库。
        return self.context.application.get_standard(standard_id)

    def open_industry_benchmark(self):
        standard = self._library_standard(self._selected_library_standard_id())
        if standard is None:
            return
        adapter = standard_adapter(standard.id)
        if adapter is None or adapter.trial_dialog is None:
            return
        try:
            dialog = adapter.trial_dialog(standard, self.context.word_report_writer, self)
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
        self.standard_confirmation_label.setText(confirmation)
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
                self.standard_indicator_table.setItem(detail_row, column, _item(value))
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

    def _selection_mode(self) -> StandardSelectionMode:
        """新建评价固定使用**当前正式可评价**标准（ECQ-RS05 M2 §四）。

        请求模型仍带 ``selection_mode`` 字段：既有存档、历史记录与领域层
        （``StandardSelectionMode`` 的 CURRENT / HISTORICAL / FUTURE 语义）都保持不变，
        只是普通界面不再提供“历史 / 尚未实施”入口——0.2.0 没有它们的用户用途。
        """

        return StandardSelectionMode.CURRENT

    def _standards_for_selection(self) -> list[StandardDefinition]:
        return self.context.application.list_standards_for_selection(date.today(), self._selection_mode())

    def _formally_evaluable_standards(self) -> list[StandardDefinition]:
        """当前选择方式下**可以正式评价**的标准（正式评价范围注册表决定）。"""

        standards = filter_formally_evaluable(self._standards_for_selection())
        def primary(standard):
            adapter = standard_adapter(standard.id)
            return bool(adapter and adapter.primary_evaluation)

        return sorted(standards, key=primary, reverse=True)

    def refresh_standard_combo(self) -> None:
        selected = self.eval_standard.currentData() if self.eval_standard.count() else None
        self.eval_standard.blockSignals(True)
        self.eval_standard.clear()
        # 库里“有”这个标准 ≠ 软件“正式支持评价”这个标准。下拉框只提供正式评价
        # 范围内的标准，其余标准仍留在标准库中作为目录/参考资料。
        evaluable = self._formally_evaluable_standards()
        for standard in evaluable:
            self.eval_standard.addItem(f"{standard.number} {standard.title}", standard.id)
        restored = False
        if selected:
            index = self.eval_standard.findData(selected)
            if index >= 0:
                self.eval_standard.setCurrentIndex(index)
                restored = True
        if not restored and self.eval_standard.count():
            # Editable combo boxes keep an empty edit line after clear(); set
            # the first valid standard explicitly so the default really is
            # the first standard in the newly selected version scope.
            self.eval_standard.setCurrentIndex(0)
        self.eval_standard.blockSignals(False)
        count = self.eval_standard.count()
        direct_selection = 2 <= count <= 5
        for button in self.eval_standard_choice_group.buttons():
            self.eval_standard_choice_group.removeButton(button)
            self.eval_standard_choices_layout.removeWidget(button)
            button.hide()
            button.deleteLater()
        if direct_selection:
            for index in range(count):
                radio = QRadioButton(self.eval_standard.itemText(index))
                self.eval_standard_choice_group.addButton(radio, index)
                self.eval_standard_choices_layout.addWidget(radio)
        self.eval_standard_choices.setVisible(direct_selection)
        self.eval_standard.setVisible(count > 5)
        self.eval_standard.setEnabled(count > 5)
        self.eval_standard_summary.setVisible(count <= 1)
        names = "、".join(f"{item.number} {item.title}" for item in evaluable)
        self.eval_standard.setToolTip(f"本版本正式评价范围：{names}。" if names else _NO_FORMAL_STANDARD)
        self._standard_changed()

    @staticmethod
    def _display_product_name(product, product_name_counts: Counter[str]) -> str:
        display_name = product.name
        if product_name_counts[product.name] > 1:
            indicator_names = "、".join(indicator.name for indicator in product.indicators)
            display_name = f"{product.name}（指标：{indicator_names}）"
        return display_name

    def _selection_levels_for_standard(self) -> list[SelectionLevel]:
        if self.current_standard and self.current_standard.selection_schema:
            return list(self.current_standard.selection_schema)
        # Legacy definitions have one flat product/process list.  Treat it as
        # a one-level schema so all old packages use the same selector code.
        return [SelectionLevel(key="product", label="产品/工序", required=True)]

    def _clear_selection_form(self) -> None:
        while self.selection_form.count():
            item = self.selection_form.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.selection_widgets = []

    def _product_selection_value(self, product, level: SelectionLevel) -> str:
        value = product.selection_values.get(level.key)
        if value is not None and str(value).strip():
            return str(value).strip()
        # Fallback for legacy rules without selection metadata.
        return product.name

    def _selection_raw_value(self, level_index: int) -> str | None:
        if level_index < 0 or level_index >= len(self.selection_widgets):
            return None
        _level, combo = self.selection_widgets[level_index]
        data = combo.currentData()
        if not data:
            return None
        text = str(data)
        if text.startswith("__product__:"):
            product_id = text.split(":", 1)[1]
            product = next(
                (item for item in (self.current_standard.products if self.current_standard else []) if item.id == product_id),
                None,
            )
            return self._product_selection_value(product, self.selection_widgets[level_index][0]) if product else None
        if text.startswith("__value__:"):
            return text.split(":", 1)[1]
        return text

    def _products_matching_selection(self, before_level: int | None = None) -> list:
        if self.current_standard is None:
            return []
        products = list(self.current_standard.products)
        limit = len(self.selection_widgets) if before_level is None else before_level
        for index in range(limit):
            selected = self._selection_raw_value(index)
            if selected is None:
                continue
            level = self.selection_widgets[index][0]
            products = [
                product for product in products
                if self._product_selection_value(product, level) == selected
            ]
        return products

    def _populate_selection_levels(self, start_index: int = 0) -> None:
        if self.current_standard is None:
            return
        levels = self._selection_levels_for_standard()
        product_name_counts = Counter(product.name for product in self.current_standard.products)
        for index in range(start_index, len(self.selection_widgets)):
            level, combo = self.selection_widgets[index]
            old_data = combo.currentData()
            candidates = self._products_matching_selection(index)
            grouped: dict[str, list] = {}
            for product in candidates:
                grouped.setdefault(self._product_selection_value(product, level), []).append(product)
            combo.blockSignals(True)
            combo.clear()
            if not grouped:
                combo.addItem("暂无可选项", None)
            else:
                for value, group in grouped.items():
                    # At the final level retain the old duplicate-product
                    # behaviour by showing indicator names and binding the
                    # item directly to one product ID.
                    if index == len(levels) - 1 and len(group) > 1:
                        for product in group:
                            combo.addItem(self._display_product_name(product, product_name_counts), f"__product__:{product.id}")
                    else:
                        combo.addItem(value, f"__value__:{value}")
            if old_data is not None:
                restored = combo.findData(old_data)
                if restored >= 0:
                    combo.setCurrentIndex(restored)
            if combo.currentIndex() < 0 and combo.count() and combo.itemData(0) is not None:
                combo.setCurrentIndex(0)
            combo.blockSignals(False)

    def _sync_hidden_product(self) -> None:
        if self.current_standard is None:
            self.eval_product.setCurrentIndex(-1)
            return
        product_id: str | None = None
        if self.selection_widgets:
            last_data = self.selection_widgets[-1][1].currentData()
            if isinstance(last_data, str) and last_data.startswith("__product__:"):
                product_id = last_data.split(":", 1)[1]
            else:
                products = self._products_matching_selection()
                if len(products) == 1:
                    product_id = products[0].id
        index = self.eval_product.findData(product_id) if product_id else -1
        self.eval_product.blockSignals(True)
        self.eval_product.setCurrentIndex(index)
        self.eval_product.blockSignals(False)

    def _rebuild_selection_widgets(self) -> None:
        self._clear_selection_form()
        if self.current_standard is None:
            return
        for index, level in enumerate(self._selection_levels_for_standard()):
            combo = QComboBox()
            combo.setMinimumWidth(280)
            combo.setPlaceholderText(f"请选择{level.label}")
            combo.currentIndexChanged.connect(
                lambda _value=0, level_index=index: self._selection_level_changed(level_index)
            )
            self.selection_form.addRow(level.label, combo)
            self.selection_widgets.append((level, combo))
        self._populate_selection_levels(0)
        self._sync_hidden_product()

    def _selection_level_changed(self, level_index: int) -> None:
        self._populate_selection_levels(level_index + 1)
        self._sync_hidden_product()
        self._refresh_input_table()


    def evaluation_editor(self, standard_id: str | None = None):
        if standard_id is None and self.current_standard is not None:
            standard_id = self.current_standard.id
        return self._evaluation_editors.get(standard_id)

    def _editor_inputs_changed(self, editor):
        if editor is not self.evaluation_editor():
            return
        self.last_result_id = None
        self._sync_editor_product(editor.invalidate())
        if editor.refresh_readiness_on_input:
            self.refresh_formal_evaluation_readiness()
        else:
            self._sync_evaluation_actions()

    def _sync_editor_product(self, product_id):
        if product_id is not None:
            index = self.eval_product.findData(product_id)
            if index >= 0:
                self.eval_product.blockSignals(True)
                self.eval_product.setCurrentIndex(index)
                self.eval_product.blockSignals(False)

    def _set_evaluation_view(self) -> None:
        active_editor = self.evaluation_editor()
        for editor in self._evaluation_editors.values():
            editor.show(editor is active_editor)
        show_generic = active_editor is None
        self.generic_form_container.setVisible(show_generic)
        self.input_controls_container.setVisible(show_generic)
        self.generic_result_section.setVisible(show_generic)

    def _refresh_official_source_controls(self) -> None:
        """「查看标准原文」只使用已登记的官方来源；未登记时禁用并如实说明。"""

        standard_id = self.eval_standard.currentData() if hasattr(self, "eval_standard") else None
        url = official_source_url(standard_id) if standard_id else None
        platform = official_source_platform_name(url) if url else NO_OFFICIAL_SOURCE_LABEL
        button = getattr(self, "eval_standard_open", None)
        if button is not None:
            button.setEnabled(url is not None)
            button.setToolTip(platform)
        status = getattr(self, "eval_official_status", None)
        if status is not None:
            status.setText(platform)
        support = getattr(self, "eval_support_label", None)
        if support is not None:
            support.setText(software_support_text(standard_id) if standard_id else "—")


    def _standard_changed(self) -> None:
        standard_id = self.eval_standard.currentData()
        radio = self.eval_standard_choice_group.button(self.eval_standard.currentIndex())
        if radio is not None:
            radio.setChecked(True)
        mode = self._selection_mode()
        self.current_standard = (
            self.context.application.get_standard_for_evaluation(standard_id, date.today(), mode)
            if standard_id else None
        )
        self.eval_standard_summary.setText(
            f"{self.current_standard.number}　{self.current_standard.title}" if self.current_standard else ""
        )
        self.eval_product.blockSignals(True)
        self.eval_product.clear()
        if self.current_standard:
            product_name_counts = Counter(product.name for product in self.current_standard.products)
            for product in self.current_standard.products:
                display_name = self._display_product_name(product, product_name_counts)
                self.eval_product.addItem(display_name, product.id)
            self.eval_date.setDate(QDate.currentDate())
            warning = self.current_standard.selection_warning(date.today())
            # 新建评价只提供“当前正式可评价”的标准，因此正常情况下这里没有需要重复的
            # 说明；只有规则数据本身带出的警告（例如尚未实施）才显示。
            self.eval_standard_status.setText(warning or "")
        else:
            self.eval_standard_status.clear()
        self.eval_standard_status.setVisible(bool(self.eval_standard_status.text()))
        self.eval_product.blockSignals(False)
        self._refresh_official_source_controls()
        self._set_evaluation_view()
        editor = self.evaluation_editor()
        if editor is not None:
            self._clear_selection_form()
            self.last_result_id = None
            self._sync_editor_product(editor.activate(self.current_standard))
            if self.pages.currentWidget() is self.page_widgets["evaluation"]:
                self._unvisited_editors.discard(editor)
        else:
            self._rebuild_selection_widgets()
            self._refresh_input_table()
        self.refresh_formal_evaluation_readiness()

    def _product_changed(self) -> None:
        editor = self.evaluation_editor()
        if editor is not None:
            editor.select_product(self.eval_product.currentData())
            return
        self._refresh_input_table()

    def _set_input_mode(self, mode: InputMode) -> None:
        """Update the hidden request field from the visible mode buttons."""
        index = self.eval_mode.findData(mode.value)
        if index < 0:
            return
        self.eval_mode.blockSignals(True)
        self.eval_mode.setCurrentIndex(index)
        self.eval_mode.blockSignals(False)
        self._sync_mode_buttons()
        self._refresh_input_table()

    def _sync_mode_buttons(self) -> None:
        if not hasattr(self, "direct_mode_button"):
            return
        mode = self.eval_mode.currentData()
        self.direct_mode_button.setChecked(mode == InputMode.DIRECT.value)
        self.detail_mode_button.setChecked(mode == InputMode.DETAIL.value)

    def _select_product_by_id(self, product_id: str) -> bool:
        product = next(
            (item for item in (self.current_standard.products if self.current_standard else []) if item.id == product_id),
            None,
        )
        if product is None:
            return False
        hidden_index = self.eval_product.findData(product_id)
        if hidden_index < 0:
            return False
        self.eval_product.blockSignals(True)
        self.eval_product.setCurrentIndex(hidden_index)
        self.eval_product.blockSignals(False)
        if not self.selection_widgets:
            self._refresh_input_table()
            return True
        levels = self._selection_levels_for_standard()
        for index, (level, combo) in enumerate(self.selection_widgets):
            value = self._product_selection_value(product, level)
            item_index = combo.findData(f"__value__:{value}")
            if index == len(levels) - 1:
                duplicate_index = combo.findData(f"__product__:{product.id}")
                if duplicate_index >= 0:
                    item_index = duplicate_index
            if item_index < 0:
                return False
            combo.blockSignals(True)
            combo.setCurrentIndex(item_index)
            combo.blockSignals(False)
            if index < len(levels) - 1:
                self._populate_selection_levels(index + 1)
        self._sync_hidden_product()
        self._refresh_input_table()
        return self.eval_product.currentData() == product_id

    def _selected_product(self):
        if self.current_standard is None:
            return None
        product_id = self.eval_product.currentData()
        return next((product for product in self.current_standard.products if product.id == product_id), None)

    def _refresh_input_table(self) -> None:
        if not hasattr(self, "eval_inputs"):
            return
        product = self._selected_product()
        mode = InputMode(self.eval_mode.currentData())
        self.eval_inputs.setRowCount(0)
        if product is None or self.evaluation_editor() is not None:
            return
        definitions = {definition.key: definition for definition in product.input_definitions if mode in definition.modes}
        for indicator in product.indicators:
            definitions.update(
                {definition.key: definition for definition in indicator.input_definitions if mode in definition.modes}
            )
        for definition in definitions.values():
            row = self.eval_inputs.rowCount()
            self.eval_inputs.insertRow(row)
            values = [definition.key, definition.label, "", definition.unit or "", definition.description or ""]
            for column, value in enumerate(values):
                item = _item(value)
                if column != 2:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.eval_inputs.setItem(row, column, item)
            if definition.choices:
                selector = QComboBox()
                selector.addItem("请选择", "")
                for choice in definition.choices:
                    selector.addItem(choice, choice)
                self.eval_inputs.setCellWidget(row, 2, selector)
        self.energy_table.setEnabled(mode is InputMode.DETAIL)
        self.production_table.setEnabled(mode is InputMode.DETAIL)

    def _collect_request(self) -> EvaluationRequest:
        if self.current_standard is None:
            raise ValueError("没有可用标准")
        editor = self.evaluation_editor()
        if editor is not None:
            return editor.collect_request(self._selection_mode())
        product = self._selected_product()
        definitions = {}
        if product is not None:
            definitions.update({definition.key: definition for definition in product.input_definitions})
            for indicator in product.indicators:
                definitions.update({definition.key: definition for definition in indicator.input_definitions})
        inputs = {}
        for row in range(self.eval_inputs.rowCount()):
            key = self.eval_inputs.item(row, 0).text()
            selector = self.eval_inputs.cellWidget(row, 2)
            if isinstance(selector, QComboBox):
                selected = selector.currentData()
                value = str(selected).strip() if selected not in (None, "") else ""
            else:
                value = self.eval_inputs.item(row, 2).text().strip()
            unit = self.eval_inputs.item(row, 3).text().strip() or None
            if value:
                definition = definitions.get(key)
                if definition and definition.data_type is DataType.BOOLEAN:
                    normalized = value.lower()
                    if normalized in {"是", "true", "1", "yes", "y"}:
                        parsed_value = True
                    elif normalized in {"否", "false", "0", "no", "n"}:
                        parsed_value = False
                    else:
                        raise ValueError(f"{definition.label} 必须填写“是”或“否”")
                else:
                    parsed_value = value
                inputs[key] = InputValue(value=parsed_value, unit=unit)
        energy_lines = []
        for row in range(self.energy_table.rowCount()):
            values = [self.energy_table.item(row, column).text().strip() if self.energy_table.item(row, column) else "" for column in range(10)]
            if not values[0]:
                continue
            energy_lines.append(
                EnergyLine(
                    line_id=values[0],
                    energy_name=values[1],
                    category_key=values[2] or None,
                    direction=values[3] or "input",
                    amount=values[4],
                    unit=values[5],
                    standard_coal_coefficient=values[6],
                    coefficient_unit=values[7],
                    allocation_ratio=values[8] or "1",
                    source_note=values[9] or None,
                )
            )
        production_lines = []
        for row in range(self.production_table.rowCount()):
            values = [self.production_table.item(row, column).text().strip() if self.production_table.item(row, column) else "" for column in range(8)]
            if not values[0]:
                continue
            production_lines.append(
                ProductionLine(
                    line_id=values[0],
                    product_name=values[1],
                    category_key=values[2] or None,
                    quantity=values[3],
                    unit=values[4],
                    conversion_factor=values[5] or "1",
                    qualified=(values[6] or "是") == "是",
                    source_note=values[7] or None,
                )
            )
        return EvaluationRequest(
            evaluation_date=date.today(),
            standard_id=self.current_standard.id,
            product_id=self.eval_product.currentData(),
            selection_mode=self._selection_mode(),
            input_mode=InputMode(self.eval_mode.currentData()),
            inputs=inputs,
            energy_lines=energy_lines,
            production_lines=production_lines,
            organization_name=self.eval_organization.text().strip() or None,
            project_name=self.eval_project.text().strip() or None,
            notes=self.eval_notes.text().strip() or None,
        )

    def calculate_evaluation(
        self, request: EvaluationRequest | None = None, checked: bool = False
    ) -> None:
        """计算并判级（GB 29446 专用页与通用页共用）。

        ``QPushButton.clicked`` 会附带 ``checked: bool`` 作为第一个位置参数。本方法
        的首个参数是**可选**的 ``EvaluationRequest``，所以 Qt 会把 ``False`` 当作
        request 传进来；若不识别，就会在 ``request.standard_id`` 上抛
        ``AttributeError``。该异常发生在下面的 ``try`` 之前，又会被 PySide6 吞掉，
        于是用户只看到"点了没反应"——既没有结果也没有记录。这里显式把 Bool 当作
        "没有请求"，并加一层兜底，保证槽函数永远不会静默失败。
        """
        if isinstance(request, bool):
            # QPushButton.clicked(bool) 传来的勾选状态，不是评价请求。
            request = None
        if getattr(self, "_calculating", False):
            return
        self._calculating = True
        self.calculate_button.setEnabled(False)
        self.calculate_button.setText("正在计算…")
        try:
            self._calculate_evaluation(request)
        except Exception as exc:  # noqa: BLE001 - 兜底，绝不静默
            _LOGGER.exception("计算评价时发生未预期错误")
            QMessageBox.critical(
                self,
                "计算失败",
                f"计算未完成（{type(exc).__name__}）。详细信息已写入日志，请重试。",
            )

        finally:
            self._calculating = False
            self.refresh_formal_evaluation_readiness()

    def _calculate_evaluation(self, request: EvaluationRequest | None) -> None:
        editor = self.evaluation_editor(request.standard_id if request is not None else None)
        if editor is not None:
            self.eval_results.setRowCount(0)
            self.eval_summary.clear()
            previous_id = editor.saved_id
            try:
                target = editor.calculate(self.context.application, self.current_standard, self._selection_mode(), request)
            finally:
                self.last_result_id = editor.saved_id
                if editor.saved_id is not None and editor.saved_id != previous_id:
                    year = period_year(request.notes) if request is not None else editor.year_input.text().strip()
                    if valid_period_year(year):
                        self._evaluation_preferences.setValue("evaluation/statistics_year", year)
                        self._evaluation_preferences.sync()
                        for fresh_editor in self._unvisited_editors:
                            with QSignalBlocker(fresh_editor.year_input):
                                fresh_editor.year_input.setText(year)
                    self.mark_records_dirty()
                    self.refresh_home()
            if target is not None:
                self.evaluation_scroll.ensureWidgetVisible(target)
            return
        try:
            request = request or self._collect_request()
            is_preview = request.selection_mode is StandardSelectionMode.FUTURE
            result = self.context.application.preview_evaluation(request) if is_preview else self.context.application.evaluate(request)
        except Exception as exc:
            QMessageBox.critical(self, "无法计算", _friendly_error(exc, "计算和判级"))
            return
        self.last_result_id = None if is_preview else result.evaluation_id
        self.eval_results.setRowCount(0)
        counts = Counter(item.grade for item in result.results)
        summary = "；".join(
            f"{GRADE_LABELS[grade]} {counts.get(grade, 0)} 项"
            for grade in (
                Grade.LEVEL_1,
                Grade.LEVEL_2,
                Grade.LEVEL_3,
                Grade.NOT_QUALIFIED,
                Grade.INCOMPLETE,
                Grade.NOT_APPLICABLE,
            )
            if counts.get(grade, 0)
        ) or "无指标结果"
        self.eval_summary.setText(f"等级汇总：{summary}（仅统计，不生成总体等级）")
        for item in result.results:
            row = self.eval_results.rowCount()
            self.eval_results.insertRow(row)
            base = item.base_thresholds
            thresholds = item.corrected_thresholds
            references = "; ".join(
                f"p.{ref.page}" + (f" {ref.clause}" if ref.clause else "") + (f" {ref.table}" if ref.table else "")
                for ref in item.source_references
            )
            values = [
                item.indicator_name,
                item.actual_value,
                item.unit,
                base.get("LEVEL_1"),
                base.get("LEVEL_2"),
                base.get("LEVEL_3"),
                thresholds.get("LEVEL_1"),
                thresholds.get("LEVEL_2"),
                thresholds.get("LEVEL_3"),
                GRADE_LABELS[item.grade],
                "；".join(item.warnings),
                ", ".join(str(ref.page) for ref in item.source_references),
                "; ".join(filter(None, {ref.clause for ref in item.source_references} | {ref.table for ref in item.source_references})),
                references,
            ]
            for column, value in enumerate(values):
                cell = _item(value, align_right=column in {1, 3, 4, 5, 6, 7, 8})
                if item.grade is Grade.NOT_QUALIFIED:
                    cell.setBackground(Qt.GlobalColor.red)
                self.eval_results.setItem(row, column, cell)
        self.refresh_home()
        if not is_preview:
            # 新记录只把「评价记录」标记为待刷新，不在这一刻读取 200 条。
            self.mark_records_dirty()
        message = "预览完成：尚未实施标准仅供参考，未保存正式评价记录。" if is_preview else "单项判级已完成并保存。"
        QMessageBox.information(self, "预览完成" if is_preview else "计算完成", message)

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
                cell = _item(value, align_right=column == 3)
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

    def view_record(self, evaluation_id: str) -> None:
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
                page.show_record(loaded, view, reason)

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

    def _load_request_into_form(self, request: EvaluationRequest) -> bool:
        """Populate the wizard from a saved request without changing its data."""
        # ECQ-RS05 M2 §四：普通界面不再提供版本范围选择。请求里的 ``selection_mode``
        # 仍按原值保留（历史存档/领域层语义不变），只是不再驱动任何界面控件。
        standard_index = self.eval_standard.findData(request.standard_id)
        if standard_index < 0:
            # “库里没有”“软件不正式支持”“当前选择方式取不到”是三件事，提示必须区分。
            # 后两种情况的调用方（基于此记录重新评价）在调用本方法之前已经给出模态提示，
            # 因此这里只更新页面上的状态文字：同一件事不说两遍，也不从加载函数里弹框。
            if self._library_standard(request.standard_id) is None:
                QMessageBox.warning(self, "标准不可用", "该评价使用的标准未安装，无法基于此记录重新评价。")
            elif not supports_formal_evaluation(request.standard_id):
                self.eval_standard_status.setText(
                    f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，不能重新发起正式评价；原记录仍可查看。"
                )
            else:
                self.eval_standard_status.setText(
                    "该标准当前不在可正式评价的标准列表中，请安装完整的新版本后重试。"
                )
            return False
        self.eval_standard.setCurrentIndex(standard_index)
        if not self._select_product_by_id(request.product_id):
            QMessageBox.warning(self, "产品不可用", "该评价使用的产品/工序当前不在标准规则中。")
            return False
        mode_index = self.eval_mode.findData(request.input_mode.value)
        if mode_index >= 0:
            self.eval_mode.setCurrentIndex(mode_index)
        self._sync_mode_buttons()
        self.eval_date.setDate(QDate(request.evaluation_date.year, request.evaluation_date.month, request.evaluation_date.day))
        self.eval_organization.setText(request.organization_name or "")
        self.eval_project.setText(request.project_name or "")
        self.eval_notes.setText(request.notes or "")
        editor = self.evaluation_editor(request.standard_id)
        if editor is not None:
            editor.load_request(request)
        self._refresh_input_table()
        input_rows = {self.eval_inputs.item(row, 0).text(): row for row in range(self.eval_inputs.rowCount())}
        for key, value in request.inputs.items():
            row = input_rows.get(key)
            if row is not None:
                selector = self.eval_inputs.cellWidget(row, 2)
                if isinstance(selector, QComboBox):
                    text_value = (
                        "是" if value.value is True else "否" if value.value is False
                        else str(value.value)
                    )
                    index = selector.findData(text_value)
                    if index >= 0:
                        selector.setCurrentIndex(index)
                else:
                    self.eval_inputs.item(row, 2).setText(str(value.value))
                self.eval_inputs.item(row, 3).setText(value.unit or "")
        self.energy_table.setRowCount(0)
        for line in request.energy_lines:
            self._append_blank_row(
                self.energy_table,
                [
                    line.line_id, line.energy_name, line.category_key or "", line.direction,
                    str(line.amount), line.unit, str(line.standard_coal_coefficient),
                    line.coefficient_unit, str(line.allocation_ratio), line.source_note or "",
                ],
            )
        self.production_table.setRowCount(0)
        for line in request.production_lines:
            self._append_blank_row(
                self.production_table,
                [
                    line.line_id, line.product_name, line.category_key or "", str(line.quantity),
                    line.unit, str(line.conversion_factor), "是" if line.qualified else "否", line.source_note or "",
                ],
            )
        return True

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
        self.refresh_standard_combo()
        new_request = request.model_copy(update={"selection_mode": StandardSelectionMode.CURRENT})
        if self._load_request_into_form(new_request):
            self.last_result_id = None
            self.eval_results.setRowCount(0)
            self.eval_summary.setText("")
            editor = self.evaluation_editor()
            if editor is not None:
                editor.invalidate()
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
        organization = self.record_table.item(self.record_table.currentRow(), 0).text()
        if QMessageBox.question(self, "确认删除", f"删除“{organization}”的这条对标记录？原始追溯数据会保留。", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.context.application.delete_evaluation(evaluation_id)
        self.refresh_all()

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
        QMessageBox.information(self, "备份完成", f"数据库备份已保存到：{path}")

    def restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "恢复备份", "", "UEBench备份 (*.uebackup)")
        if not path:
            return
        if QMessageBox.question(self, "确认恢复", "恢复会替换当前数据库，软件会先创建数据库备份。是否继续？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.context.application.restore_backup(Path(path))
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
            revision = self.context.database.current_revision()
        except Exception:
            revision = None
        return DiagnosticsFacts(
            product_version=__version__,
            data_directory=str(self.context.paths.root),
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

    def open_selected_standard_for_evaluation(self) -> None:
        """新建评价页 / 标准依据：打开当前所选标准的官方来源页面。"""

        standard_id = self.eval_standard.currentData()
        if not standard_id:
            QMessageBox.warning(self, "未选择标准", "请先选择标准后再查看标准原文。")
            return
        self.open_official_source(standard_id)

    # ------------------------------------------------------------------
    # 从标准库进入「新建评价」（ECQ-RS05 §六/§七）
    # ------------------------------------------------------------------

    def start_formal_evaluation(self) -> None:
        """首页「开始正式评价」：进入新建评价并选中正式评价范围内的标准。"""

        evaluable = self._formally_evaluable_standards()
        if not evaluable:
            QMessageBox.information(
                self, "暂无可正式评价的标准", _NO_FORMAL_STANDARD
            )
            return
        current_id = self.eval_standard.currentData()
        self.open_evaluation_for_standard(current_id or evaluable[0].id)

    def start_evaluation_for_selected_standard(self) -> None:
        """标准库「用该标准新建评价」：只有正式评价范围内的标准可用。"""

        standard_id = self._selected_library_standard_id()
        if standard_id is None:
            QMessageBox.warning(self, "未选择", "请先在标准库中选择一个标准。")
            return
        self.open_evaluation_for_standard(standard_id)

    def open_evaluation_for_standard(self, standard_id: str | None) -> bool:
        """在「新建评价」中选中 ``standard_id``；范围之外的标准不提供评价入口。

        返回 ``True`` 表示已经带着该标准进入「新建评价」页面。
        """

        if not supports_formal_evaluation(standard_id):
            QMessageBox.information(
                self,
                FORMAL_EVALUATION_UNSUPPORTED_LABEL,
                f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，本版本不能发起正式评价；"
                "标准原文仍可在标准库中查看。",
            )
            return False
        if self.eval_standard.currentData() == standard_id:
            self.navigate("evaluation")
            return True
        self.refresh_standard_combo()
        combo_index = self.eval_standard.findData(standard_id)
        if combo_index < 0:
            QMessageBox.warning(
                self,
                "标准不可用",
                "该标准当前不在可正式评价的标准列表中，请安装完整的新版本后重试。",
            )
            return False
        self.eval_standard.setCurrentIndex(combo_index)
        self._standard_changed()
        self.navigate("evaluation")
        return True


def create_main_window(context: AppContext) -> MainWindow:
    return MainWindow(context)
