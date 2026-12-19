"""UI release-scope and RS05 product simplification gates.

These tests exercise the real offscreen Qt widgets against the application context.
They cover timestamp presentation, formal evaluation scope, official source links,
standard-library information, supported-standard navigation, settings, and the
absence of user-facing package management or Excel import/evaluation workflows.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
)

from uebench.application.evaluation_support import (
    SUPPORTED_EVALUATION_STANDARD_IDS,
    supports_formal_evaluation,
)
from uebench.application.official_sources import (
    NO_OFFICIAL_SOURCE_LABEL,
    OFFICIAL_SOURCE_PLATFORM_NAME,
    VIEW_OFFICIAL_SOURCE_BUTTON_TEXT,
    official_source_url,
)
from tests.support.contexts import create_isolated_context
from uebench.domain.models import StandardDefinition
from uebench.ui.coal_desktop import gb29446_rule_is_compatible
from uebench.ui.main_window import (
    STANDARD_SCOPE_PENDING_LABEL,
    MainWindow,
)
from uebench.ui.presentation import format_local_datetime

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_KEY = ROOT / "src" / "uebench" / "resources" / "update_public_key.pem"
BUNDLED_PACKAGE = ROOT / "release" / "standard-packages" / "initial-standard-package-published.uebench"
GB29446_DEFINITION = ROOT / "data" / "definitions" / "gb-29446-2019.json"

GB29446_ID = "gb-29446-2019"
#: Owner 逐字确认的 GB 29446—2019 适用范围；界面必须原文照登，不得改写。
GB29446_SCOPE_TEXT = (
    "适用于煤炭行业煤炭洗选过程选煤电力单耗的计算、考核，以及新建和改扩建企业的电力单耗控制。"
)
#: ``YYYY-MM-DD HH:MM:SS`` — the ordinary user-facing timestamp shape.
SECONDS_PRECISION = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
#: Microseconds, i.e. the reported defect ``2026-10-04 15:31:39.338366``.
MICROSECONDS = re.compile(r"\.\d{3,}")

#: 标准库表格保留的列（顺序即用户看到的顺序）。
COLUMN_SUPPORT_STATUS = 4
#: 「计算与判定说明」的富文本行分隔符。
EXPLANATION_LINE_BREAK = "<br>"


@pytest.fixture(autouse=True)
def _silence_dialogs(monkeypatch):
    """No modal box may block: the ordinary flows really do open message boxes.

    ``QMessageBox.warning/information/critical`` run a nested event loop, which
    would hang an offscreen run forever.  Individual tests re-patch these when
    they care about the text.
    """
    for name in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
    yield


def _gb29446_definition() -> StandardDefinition:
    """The repo's authoritative GB 29446—2019 r2 definition (source of scope metadata)."""

    return StandardDefinition.model_validate_json(GB29446_DEFINITION.read_text(encoding="utf-8"))


def _unsupported_definition(index: int) -> StandardDefinition:
    """A valid, published, currently effective standard that is **not** formally evaluable.

    It is structurally a copy of the GB 29446 definition with a different identity, so
    the library really does hold "many more" standards than the combo offers without
    depending on the content of the release package.
    """

    data = copy.deepcopy(json.loads(GB29446_DEFINITION.read_text(encoding="utf-8")))
    data.update(
        {
            "id": f"gb-0000{index}-2026",
            "number": f"GB 0000{index}-2026",
            "version": "2026",
            "title": f"对照产品{index}单位产品能源消耗限额",
            "standard_family_id": f"GB 0000{index}",
            "rule_revision": 1,
            "publication_status": "published",
            "publication_date": "2025-06-01",
            "effective_date": "2026-01-01",
        }
    )
    return StandardDefinition.model_validate(data)


def _install_library(context) -> None:
    """Install a realistic library: the release package when available, plus fixtures."""

    application = context.application
    if BUNDLED_PACKAGE.is_file() and application.has_package_service():
        application.install_package(BUNDLED_PACKAGE)
    installed_gb = next(
        (item for item in application.list_library_standards() if item.id == GB29446_ID), None
    )
    if installed_gb is None or not gb29446_rule_is_compatible(installed_gb):
        # The bundle is the release artifact; when it is unavailable (or still carries
        # the legacy GB 29446 revision) fall back to the repo's authoritative r2 file.
        context.standards.install(_gb29446_definition())
    for index in (1, 2):
        context.standards.install(_unsupported_definition(index))


@pytest.fixture()
def installed_context(tmp_path: Path, monkeypatch):
    from uebench.application import product_scope

    variants = {_unsupported_definition(i).id for i in (1, 2)}
    monkeypatch.setattr(product_scope, "CATALOGUE_IDS", product_scope.CATALOGUE_IDS | variants)
    context = create_isolated_context(tmp_path / "appdata", public_key_path=PUBLIC_KEY)
    _install_library(context)
    try:
        yield context
    finally:
        context.database.dispose()


@pytest.fixture()
def window(qt_app: QApplication, installed_context):
    win = MainWindow(installed_context.desktop)
    try:
        yield win
    finally:
        win.close()


def _library_row(window: MainWindow, standard_id: str) -> int:
    """Row index of ``standard_id`` in the standard-library table."""

    for row in range(window.standard_table.rowCount()):
        item = window.standard_table.item(row, 0)
        if item is not None and item.data(Qt.ItemDataRole.UserRole) == standard_id:
            return row
    pytest.fail(f"标准库中找不到 {standard_id}")


def _first_unsupported_id(window: MainWindow) -> str:
    for standard in window.context.application.list_library_standards():
        if standard.id == "gb-00001-2026" and not supports_formal_evaluation(standard.id):
            return standard.id
    pytest.fail("标准库中应至少存在一个未纳入正式评价范围的标准")


def _evaluate_gb29446(window: MainWindow, *, electricity: str = "560", raw_coal: str = "100") -> None:
    """Fill the real GB 29446 form and press the real 计算并判级 button."""

    coal_editor = window.evaluation_editor("gb-29446-2019")
    coal_editor.gb29446_organization.setText("合成选煤企业")
    coal = coal_editor.gb29446_coal_type
    index = coal.findText("炼焦煤")
    assert index >= 0, "煤种下拉框缺少炼焦煤"
    coal.setCurrentIndex(index)
    process = coal_editor.gb29446_process
    index = process.findData("重介")
    assert index >= 0, "选煤工艺下拉框缺少重介"
    process.setCurrentIndex(index)
    coal_editor.gb29446_electricity.setText(electricity)
    coal_editor.gb29446_raw_coal.setText(raw_coal)
    window.calculate_button.click()
    assert window.last_result_id is not None, coal_editor.gb29446_result_message.text()


# ---------------------------------------------------------------------------
# §三 正式评价范围 = GB 29446—2019
# ---------------------------------------------------------------------------


def test_new_evaluation_combo_offers_exactly_the_formally_supported_standards(window) -> None:
    library_ids = {item.id for item in window.context.application.list_library_standards()}
    assert GB29446_ID in library_ids
    assert len(library_ids) > 3, "标准库应远多于正式评价范围内的标准"

    offered = {window.eval_standard.itemData(index) for index in range(window.eval_standard.count())}
    assert offered == set(SUPPORTED_EVALUATION_STANDARD_IDS) == {GB29446_ID, "gb-21342-2025", "gb-16780-2021"}
    assert window.eval_standard.currentData() == GB29446_ID
    assert window.eval_support_label.text() == "正式评价"


def test_unsupported_standard_cannot_reach_formal_evaluation(window) -> None:
    unsupported_id = _first_unsupported_id(window)
    assert not supports_formal_evaluation(unsupported_id)
    # “库里有”不等于“能正式评价”：它在下拉框里根本不被提供。
    assert window.eval_standard.findData(unsupported_id) == -1
    window.navigation.setCurrentRow(1)
    assert window.open_evaluation_for_standard(unsupported_id) is False
    assert window.navigation.currentRow() == 1, "被拒绝的标准不得跳进新建评价"
    assert window.eval_standard.findData(unsupported_id) == -1
    assert window.eval_standard.currentData() == GB29446_ID


def test_home_page_affords_formal_evaluation_only_from_the_registry(window) -> None:
    for button in (window.home_start_evaluation, window.home_empty_start):
        window.navigate("home")
        assert not button.isHidden()
        assert button.isEnabled()
        button.click()
        assert window.pages.currentWidget() is window.page_widgets["evaluation"]
        assert window.eval_standard.currentData() == GB29446_ID


# ---------------------------------------------------------------------------
# §二 时间显示（A：报障缺陷）
# ---------------------------------------------------------------------------


def test_record_list_renders_local_seconds_precision(window) -> None:
    _evaluate_gb29446(window)
    window.refresh_records()
    assert window.record_table.rowCount() == 1
    stored = window.context.application.list_recent_evaluations(1)[0]

    rendered = window.record_table.item(0, 5).text()
    assert SECONDS_PRECISION.fullmatch(rendered), rendered
    assert "." not in rendered, f"普通列表不得显示微秒：{rendered}"
    assert rendered == format_local_datetime(stored.created_at)
    assert window.record_table.item(0, 0).text() == (stored.organization_name or "未填写企业名称")

    window.refresh_home()
    home_rendered = window.home_recent.item(0, 4).text()
    assert SECONDS_PRECISION.fullmatch(home_rendered), home_rendered
    assert home_rendered == format_local_datetime(stored.created_at)


def test_record_detail_renders_local_seconds_precision(window) -> None:
    _evaluate_gb29446(window)
    window.refresh_records()
    window.record_table.selectRow(0)
    window.view_selected_record()

    dialog = window.record_detail_page
    content = dialog.findChild(QTextEdit, "record_detail_content")
    assert content is not None
    text = content.toPlainText()
    stored = window.context.application.get_evaluation(window.last_result_id)[1]
    expected = format_local_datetime(stored.evaluated_at)
    assert SECONDS_PRECISION.fullmatch(expected), expected

    time_lines = [line for line in text.splitlines() if line.startswith("评价时间：")]
    assert time_lines == [f"评价时间：{expected}"]
    assert MICROSECONDS.search(time_lines[0]) is None
    date_lines = [line for line in text.splitlines() if line.startswith("评价日期：")]
    assert date_lines and MICROSECONDS.search(date_lines[0]) is None


def test_settings_replaces_ordinary_package_management(window) -> None:
    _evaluate_gb29446(window)
    window.navigate("settings")

    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    assert labels == ["首页", "标准库", "新建对标", "对标记录"]
    assert not hasattr(window, "package_history_table")
    assert not hasattr(window, "audit_table")
    assert window.settings_page.advanced_toggle.isChecked() is False
    assert window.settings_page.advanced_content.isHidden()
    assert window.settings_page.standard_library_version_value.text()
    # 后台对账历史仍可读取，普通设置页不提供手工包管理入口。
    assert isinstance(window.context.application.list_package_history(10), list)


# ---------------------------------------------------------------------------
# §六 标准库信息结构
# ---------------------------------------------------------------------------


def test_library_shows_support_status_scope_and_unsurveyed_state(window) -> None:
    gb_row = _library_row(window, GB29446_ID)
    assert window.standard_table.item(gb_row, COLUMN_SUPPORT_STATUS).text().splitlines()[0] == (
        "正式评价"
    )
    window.standard_table.selectRow(gb_row)
    assert window.standard_official_button.isEnabled()
    # 选中标准后只有一行「适用范围：<scope>」，GB 29446 用 Owner 逐字确认的原文。
    window.standard_table.selectRow(gb_row)
    assert window.standard_detail_label.text() == f"适用范围：{GB29446_SCOPE_TEXT}"
    assert GB29446_SCOPE_TEXT == (
        "适用于煤炭行业煤炭洗选过程选煤电力单耗的计算、考核，以及新建和改扩建企业的电力单耗控制。"
    )

    unsupported_id = _first_unsupported_id(window)
    other_row = _library_row(window, unsupported_id)
    assert window.standard_table.item(other_row, COLUMN_SUPPORT_STATUS).text().splitlines()[0] == (
        "未开放"
    )
    # 未重新梳理的标准只能如实显示 Owner 确认的「适用范围尚待整理」（该文字已点名字段，
    # 不再重复「适用范围：」前缀），不得由 UI 代写范围文字。
    window.standard_table.selectRow(other_row)
    assert window.standard_detail_label.text() == STANDARD_SCOPE_PENDING_LABEL
    assert window.standard_detail_label.text() == "适用范围尚待整理"
    assert STANDARD_SCOPE_PENDING_LABEL == "适用范围尚待整理"
    assert not window.standard_detail_label.text().startswith("适用范围：适用范围")


def test_library_confirmation_and_limits_follow_selected_standard(window, installed_context) -> None:
    cement_id = "gb-16780-2021"
    if not any(
        standard.id == cement_id
        for standard in window.context.application.list_library_standards()
    ):
        cement_definition = ROOT / "data" / "definitions" / "gb-16780-2021.json"
        installed_context.standards.install(
            StandardDefinition.model_validate_json(cement_definition.read_text(encoding="utf-8"))
        )
        window.refresh_all()

    window.standard_table.selectRow(_library_row(window, GB29446_ID))
    assert "当前已实现的业务核算能力已通过验收" in window.standard_confirmation_label.text()
    assert "软件交付与环境验收尚未全部完成" in window.standard_confirmation_label.text()
    coal_rows = window.standard_indicator_table.rowCount()
    assert coal_rows > 0
    assert not window.standard_indicator_table.isHidden()

    window.standard_table.selectRow(_library_row(window, cement_id))
    assert "V1.2 已批准版" in window.standard_confirmation_label.text()
    assert "分线试算" in window.standard_confirmation_label.text()
    assert "正式评价" in window.standard_confirmation_label.text()
    assert "通用硅酸盐水泥" in window.standard_detail_label.text()
    assert "海拔高于 1500 m" in window.standard_requirements_notice.text()
    table = window.standard_indicator_table
    assert table.rowCount() == 5
    assert table.horizontalHeaderItem(0).text() == "适用生产方式"
    assert [table.item(4, column).text() for column in range(1, 6)] == ["水泥制备工段电耗", "kW·h/t", "26", "29", "34"]
    assert ["全部外购熟料粉磨站" in table.item(row, 0).text() for row in range(5)] == [False] * 4 + [True]
    assert ["仅生产熟料" in table.item(row, 0).text() for row in range(5)] == [False, True, True, True, False]
    assert not window.standard_indicator_table.isHidden()
    assert window.standard_evaluate_button.isEnabled()
    assert not window.industry_button.isHidden()

    window.standard_table.selectRow(_library_row(window, "gb-00001-2026"))
    assert "仅供查阅" in window.standard_confirmation_label.text()
    assert window.standard_indicator_table.rowCount() == 0
    assert window.standard_indicator_table.isHidden()
    assert not window.standard_evaluate_button.isEnabled()

    window.standard_table.selectRow(_library_row(window, GB29446_ID))
    assert window.standard_indicator_table.rowCount() == coal_rows
    assert not window.standard_indicator_table.isHidden()


def test_library_no_longer_shows_internal_traceability_noise(window) -> None:
    headers = [
        window.standard_table.horizontalHeaderItem(column).text()
        for column in range(window.standard_table.columnCount())
    ]
    # 「版本」与「评价范围」列已删除；「适用范围」只作为选中标准后的一行说明。
    assert headers == [
        "标准编号",
        "标准名称",
        "标准状态",
        "实施日期",
        "软件用途",
    ]
    indicator_headers = [
        window.standard_indicator_table.horizontalHeaderItem(column).text()
        for column in range(window.standard_indicator_table.columnCount())
    ]
    assert "适用条件/说明" not in indicator_headers
    assert "页码" not in indicator_headers
    assert "条款/表号" not in indicator_headers
    assert "原文SHA-256" not in headers
    assert "产品/工序数" not in headers


def test_library_page_has_no_applicability_area_not_just_a_removed_column(window) -> None:
    """§六：「适用条件/说明」不只是一个被删掉的列——标准库页面上根本没有这个区。

    上一轮只删掉了下方指标表的「适用条件/说明」**列**。Owner 两次写到「删除适用条件/说明区」，
    因此这里穷举标准库页面上的每一个标签/按钮/表头/单元格文字，证明页面上不存在任何叫
    「适用条件/说明」的区域；同时证明下方指标表本身仍在（产品/工序、指标、单位、1/2/3级限额
    是核心数据，不得与列一起删掉）。
    """

    library_page = window.pages.widget(1)
    assert library_page is not None
    texts = [label.text() for label in library_page.findChildren(QLabel)]
    texts += [button.text() for button in library_page.findChildren(QPushButton)]
    # 唯一带「适用条件/修正参数」页签的输入表属于「新建评价」页，标准库页面没有任何页签容器。
    assert library_page.findChildren(QTabWidget) == []
    for table in (window.standard_table, window.standard_indicator_table):
        texts += [table.horizontalHeaderItem(column).text() for column in range(table.columnCount())]
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is not None:
                    texts.append(item.text())
    assert not [text for text in texts if "适用条件" in text], texts

    # 下方指标表本身保留：6 列核心数据，GB29446 的限额行照旧显示。
    window.standard_table.selectRow(_library_row(window, GB29446_ID))
    assert [
        window.standard_indicator_table.horizontalHeaderItem(column).text()
        for column in range(window.standard_indicator_table.columnCount())
    ] == ["选煤企业类型", "指标", "单位", "1级上限", "2级上限", "3级上限"]
    assert window.standard_indicator_table.rowCount() == 2
    assert window.standard_indicator_table.item(0, 2).text() == "kW·h/t"


def test_library_can_jump_into_new_evaluation_with_the_supported_standard(window) -> None:
    window.navigation.setCurrentRow(1)
    window.standard_table.selectRow(_library_row(window, GB29446_ID))
    assert window.standard_evaluate_button.isEnabled()
    window.standard_evaluate_button.click()
    assert window.navigation.currentRow() == 2
    assert window.eval_standard.currentData() == GB29446_ID
    assert window.current_standard is not None and window.current_standard.id == GB29446_ID

    # 未纳入正式评价范围的标准没有可执行的评价入口。
    window.navigation.setCurrentRow(1)
    window.standard_table.selectRow(_library_row(window, _first_unsupported_id(window)))
    assert window.standard_evaluate_button.isEnabled() is False
    window.standard_evaluate_button.click()
    assert window.navigation.currentRow() == 1


# ---------------------------------------------------------------------------
# §四 官方来源（不再打开本机 PDF）
# ---------------------------------------------------------------------------


def test_view_official_source_opens_the_registry_url_from_both_pages(window, monkeypatch) -> None:
    opened: list[QUrl] = []
    monkeypatch.setattr(
        "uebench.ui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url) or True,
    )
    expected = official_source_url(GB29446_ID)
    assert expected is not None

    window.navigation.setCurrentRow(1)
    window.standard_table.selectRow(_library_row(window, GB29446_ID))
    assert window.standard_official_button.text() == VIEW_OFFICIAL_SOURCE_BUTTON_TEXT
    assert window.standard_official_button.toolTip() == OFFICIAL_SOURCE_PLATFORM_NAME
    assert window.standard_official_status.isHidden()
    window.standard_official_button.click()

    window.navigation.setCurrentRow(2)
    assert window.eval_standard_open.text() == VIEW_OFFICIAL_SOURCE_BUTTON_TEXT
    assert window.eval_standard_open.toolTip() == OFFICIAL_SOURCE_PLATFORM_NAME
    window.eval_standard_open.click()

    assert [url.toString() for url in opened] == [expected, expected]
    assert QUrl(expected).host() == "std.samr.gov.cn"
    assert opened[0].host() == "std.samr.gov.cn"


def test_basis_area_has_no_duplicate_official_source_button(window, monkeypatch) -> None:
    """「四、标准依据」里重复的「查看标准原文」已删除，页面顶部统一入口仍然可用。"""

    opened: list[QUrl] = []
    monkeypatch.setattr(
        "uebench.ui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url) or True,
    )
    expected = official_source_url(GB29446_ID)
    assert expected is not None

    window.navigation.setCurrentRow(2)
    basis_buttons = [
        button for button in window.evaluation_editor("gb-29446-2019").result_section.findChildren(QPushButton)
    ]
    assert VIEW_OFFICIAL_SOURCE_BUTTON_TEXT not in [
        button.text() for button in basis_buttons
    ]

    window.eval_standard_open.click()
    assert [url.toString() for url in opened] == [expected]


def test_unregistered_standard_disables_the_official_source_control(window, monkeypatch) -> None:
    opened: list[QUrl] = []
    monkeypatch.setattr(
        "uebench.ui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url) or True,
    )
    unsupported_id = _first_unsupported_id(window)
    row = _library_row(window, unsupported_id)
    window.navigation.setCurrentRow(1)
    window.standard_table.selectRow(row)

    assert official_source_url(unsupported_id) is None
    assert window.standard_table.columnCount() == 5
    assert window.standard_official_status.text() == NO_OFFICIAL_SOURCE_LABEL
    assert window.standard_official_button.isEnabled() is False
    window.standard_official_button.click()
    assert opened == [], "未登记官方来源时不得尝试打开任何地址"


def test_ordinary_ui_never_opens_a_local_pdf(tmp_path: Path, qt_app: QApplication, monkeypatch) -> None:
    """Guard: a matching local PDF exists, yet the ordinary UI opens only the registry page."""

    context = create_isolated_context(tmp_path / "pdf-appdata", public_key_path=PUBLIC_KEY)
    standard = _gb29446_definition()
    source = context.paths.standards / "gb29446-local-source.pdf"
    source.write_bytes(b"local PDF the ordinary UI must no longer open")
    standard.source_file = source.name
    standard.source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    for product in standard.products:
        for indicator in product.indicators:
            for reference in indicator.source_references:
                reference.source_file = source.name
                reference.source_sha256 = standard.source_sha256
    context.standards.install(standard)

    window = MainWindow(context.desktop)
    opened: list[QUrl] = []
    monkeypatch.setattr(
        "uebench.ui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url) or True,
    )
    try:
        # 旧行为之所以危险：本机确实存在与该标准版本 SHA-256 一致的 PDF。
        assert context.application.find_standard_source(GB29446_ID) == source.resolve()

        window.navigation.setCurrentRow(1)
        window.standard_table.selectRow(_library_row(window, GB29446_ID))
        window.standard_official_button.click()

        window.navigation.setCurrentRow(2)
        window.eval_standard_open.click()

        _evaluate_gb29446(window)
        window.navigate("records")
        window.refresh_records()
        window.record_table.selectRow(0)
        window.view_selected_record()
        record_button = window.record_detail_page.findChild(QPushButton, "recordOfficialSourceButton")
        assert record_button is not None and record_button.isEnabled()
        record_button.click()

        assert opened, "普通界面必须能够打开官方来源页面"
        for url in opened:
            text = url.toString()
            assert url.scheme() == "https", text
            assert url.isLocalFile() is False, text
            assert "file://" not in text.lower(), text
            assert ".pdf" not in text.lower(), text
        assert {url.toString() for url in opened} == {official_source_url(GB29446_ID)}
    finally:
        window.close()
        context.database.dispose()


# ---------------------------------------------------------------------------
# §七 新建评价页面
# ---------------------------------------------------------------------------


def test_new_evaluation_page_reads_the_full_standard_and_is_not_duplicated(window) -> None:
    text = window.eval_standard.itemText(0)
    assert "GB 29446-2019" in text and "选煤电力消耗限额" in text
    # 下拉框足够宽，编号与名称都能读完。
    assert window.eval_standard.minimumWidth() >= 360
    # 新建评价只列出正式可评价的标准（ECQ-RS05 M2 §四 起不再有版本范围下拉框）；
    # 右侧状态区只在需要警告时显示文字，因此这里为空。
    assert window.eval_standard_status.text() == ""
    assert "当前有效" not in window.eval_standard_status.text()
    # 页面右上角有官方来源入口与支持状态。
    assert window.eval_standard_open.text() == VIEW_OFFICIAL_SOURCE_BUTTON_TEXT
    assert window.eval_official_status.text() == OFFICIAL_SOURCE_PLATFORM_NAME
    assert window.eval_support_label.text() == "正式评价"


def test_calculation_explanation_keeps_the_basis_in_plain_language(window) -> None:
    _evaluate_gb29446(window)
    coal_editor = window.evaluation_editor("gb-29446-2019")
    explanation = coal_editor.gb29446_explanation.text()
    # 普通情形只有三行：选煤工艺与折算系数 / 代入计算 / 判定与必要标准依据。
    lines = explanation.split(EXPLANATION_LINE_BREAK)
    assert len(lines) == 3, explanation
    assert lines[0] == "选煤工艺类型：重介，选煤工艺类型折算系数 k = 1.12"
    assert lines[1] == (
        "计算：e<sub>d</sub> = E<sub>d</sub> × k ÷ m = 560 × 1.12 ÷ 100 = 6.272 kW·h/t"
    )
    assert lines[2].startswith("判定：2级（")
    # 必要标准依据保留在判定行里（等级依据 / 计算依据 / 折算系数依据）。
    for basis in ("等级依据：", "计算依据：", "折算系数依据："):
        assert basis in lines[2]
    assert "附录A表A.1" in lines[2]
    # E_d / e_d 是真下标（富文本），不是字面量 “<sub>” 也不是纯 ASCII 的 E_d。
    assert coal_editor.gb29446_explanation.textFormat() is Qt.TextFormat.RichText
    assert "e<sub>d</sub>" in explanation and "E<sub>d</sub>" in explanation
    assert "e_d" not in explanation and "E_d" not in explanation
    # 不堆叠内部追踪术语。
    for internal in ("rule_id", "numeric_behavior", "CalculationStep", "field_id", "calculator_version"):
        assert internal not in explanation


def test_full_value_boundary_adds_the_display_caveat(window) -> None:
    """完整计算值与两位小数显示值落在限值两侧时，必须说明判级用的是完整值。"""

    _evaluate_gb29446(window)
    standard = window.context.application.get_published_standard(GB29446_ID)
    assert standard is not None
    coking = next(item for item in standard.products if item.id == "gb_29446-2019-coking-coal")
    coking_indicator = next(
        indicator for indicator in coking.indicators if "coking-coal" in indicator.id
    )
    base = coking_indicator.base_thresholds or coking_indicator.thresholds
    level_2 = Decimal(str(base.level_2.value))

    coal_editor = window.evaluation_editor("gb-29446-2019")
    coal = coal_editor.gb29446_coal_type
    coal.setCurrentIndex(coal.findText("炼焦煤"))
    process = coal_editor.gb29446_process
    # k = 1.00，因此 e_d = E_d ÷ m 可以精确落在 2 级限值之上一点点。
    process.setCurrentIndex(process.findData("跳汰、浮选联合"))
    assert coal_editor.gb29446_factor.text() == "1.00"
    coal_editor.gb29446_electricity.setText(str(level_2 + Decimal("0.0000000000000001")))
    coal_editor.gb29446_raw_coal.setText("1")
    window.calculate_button.click()

    assert window.last_result_id is not None
    # 两位小数会暗示 2 级，首屏须展示高于 2 级限值的完整值。
    assert coal_editor.gb29446_result_ed.text() == "7.0000000000000001 kW·h/t"
    assert coal_editor.gb29446_result_grade.text() == "3级"
    explanation = coal_editor.gb29446_explanation.text()
    assert explanation.split(EXPLANATION_LINE_BREAK)[-1] == (
        "判级使用完整计算值 7.0000000000000001 kW·h/t，保留两位小数会显示为 7.00 kW·h/t。"
    )
    assert len(explanation.split(EXPLANATION_LINE_BREAK)) == 4, explanation


def test_records_page_hides_the_export_and_technical_detail_buttons(window, monkeypatch) -> None:
    """「导出Excel」按钮与「查看原记录」里的「技术详情」按钮不再出现在普通界面；
    两者的能力与数据都必须保留。"""

    window.navigate("records")
    record_buttons = [button.text() for button in window.pages.widget(3).findChildren(QPushButton)]
    assert "导出Excel" not in record_buttons
    assert "查看" not in record_buttons

    _evaluate_gb29446(window)
    window.refresh_records()
    window.record_table.selectRow(0)
    evaluation_id = window._selected_record_id()
    assert evaluation_id is not None

    # 技术要求：底层 trace / rule snapshot / audit 数据必须原样保留。
    _request, result, snapshot = window.context.application.get_evaluation(evaluation_id)
    assert result.rule_snapshot_sha256 and result.numeric_profile_id
    assert snapshot.rule_revision >= 1 and snapshot.source_sha256
    assert window.context.application.list_audit(500), "审计日志不得因移除按钮而消失"

    view_button = window.record_table.cellWidget(0, 6)
    assert isinstance(view_button, QPushButton) and view_button.text() == "查看"
    view_button.click()
    dialog = window.record_detail_page
    assert "技术详情" not in [button.text() for button in dialog.findChildren(QPushButton)]
    assert dialog.findChild(QTextEdit, "record_detail_technical") is None
    content = dialog.findChild(QTextEdit, "record_detail_content")
    assert content is not None and content.toPlainText().strip(), "原记录内容仍必须可读"

    # 导出能力本轮不删除：导出入口仍在，只是不再占用普通界面按钮。
    target = window.context.data_directory / "records-export.xlsx"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(target), "Excel (*.xlsx)")),
    )
    window.export_selected_record()
    assert target.is_file(), "导出能力必须保持可用（本轮只移除普通界面按钮）"
