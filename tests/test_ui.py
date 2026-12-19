from __future__ import annotations

import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTextBrowser

import pytest

from uebench.application import evaluation_support
from uebench.application.evaluation_support import (
    FORMAL_EVALUATION_UNSUPPORTED_LABEL,
)
from uebench.application.official_sources import VIEW_OFFICIAL_SOURCE_BUTTON_TEXT
from uebench.application.package_reconciliation import FORMAL_EVALUATION_INSTALLATION_MESSAGE
from uebench.bootstrap import create_context
from tests.support.contexts import create_isolated_context
from uebench.bundled_resources import locate_user_manual
from uebench.infrastructure.backup import BackupValidationError
from uebench.ui.main_window import MainWindow
from uebench.domain.models import (
    EvaluationRequest,
    InputMode,
    InputValue,
    PackageHistoryEntry,
    PublicationStatus,
    SelectionLevel,
    StandardSelectionMode,
)

from .support.standards import make_standard

pytestmark = pytest.mark.usefixtures("synthetic_catalogue")


def _in_formal_scope(monkeypatch, *standard_ids: str) -> None:
    """Declare ``standard_ids`` as formally evaluable for this test.

    正式评价范围是应用层的固定常量，**与“标准库里有没有这个标准”无关**。需要正式
    评价入口（「新建评价」下拉框、基于记录重新评价、选择控件联动）的用例必须显式把
    自己使用的标准放进注册表，而不是依赖夹具标准恰好落在范围内——那正是 RS05 §三
    修掉的缺陷。这里扩展的是真正的注册表本身，因此界面行为仍然完全由注册表驱动。
    """

    extended = set(evaluation_support.SUPPORTED_EVALUATION_STANDARD_IDS) | set(standard_ids)
    monkeypatch.setattr(
        evaluation_support, "SUPPORTED_EVALUATION_STANDARD_IDS", frozenset(extended)
    )


def _seed_legacy_record(context, request: EvaluationRequest):
    """直接写入一条**历史**正式记录，模拟 RS05 §三 之前版本留下的范围外记录。

    ``EvaluationService.evaluate`` 现在拒绝范围外标准，但真实用户的数据库里仍存有旧版本
    （把 ``published`` 当可评价）写下的记录——这正是本修复要保护的存量数据。要覆盖“这类
    记录不得经「基于此记录重新评价」回到正式评价”，记录就必须**绕过正式写入口**直接落到
    仓储，而不能靠临时放宽注册表去伪造一次正式评价——那恰恰是修复要禁止的行为。
    """
    standard = context.application.get_published_standard(request.standard_id)
    assert standard is not None, f"夹具标准应已安装：{request.standard_id}"
    result = context.application.preview_evaluation(request)
    context.evaluations.save(request, result, standard)
    return result


def _exposed_note_inputs(window: MainWindow) -> list[str]:
    """普通界面上仍然暴露给用户的「备注」输入行标签。

    「备注」输入已从普通界面移除（历史 ``notes`` 字段与兼容读写保留），这里只检查
    **用户看得见的表单行**：内部承载控件是否仍然存在不属于本函数的判定范围。
    """

    found: list[str] = []
    for form in (window.generic_form_container, window.evaluation_editor("gb-29446-2019").form):
        layout = form.layout()
        for row in range(layout.rowCount()):
            label_item = layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
            field_item = layout.itemAt(row, QFormLayout.ItemRole.FieldRole)
            if label_item is None or field_item is None:
                continue
            label = label_item.widget()
            field = field_item.widget()
            if isinstance(field, QLineEdit) and label is not None and "备注" in label.text():
                found.append(label.text())
    return found


@pytest.fixture(autouse=True)
def _never_block_on_a_modal_dialog(monkeypatch):
    """兜底：任何用例都不得因**真实模态对话框**永久阻塞事件循环。

    ``QMessageBox.warning/critical/information`` 的静态方法会进入嵌套事件循环；offscreen
    下没有用户去点按钮，于是**永远**不返回——一次本应是断言失败的拒绝会变成整套挂死，
    pytest 连失败清单都写不出来。RS05 §三 新增了范围拒绝路径之后，这种风险从“不可能”变成
    “很容易”（任何驱动正式评价入口的用例都可能撞上）。

    这里只做**兜底**：需要断言对话框内容的用例在自己的函数体里再 ``monkeypatch.setattr``，
    函数体的补丁在后、优先级更高，仍然能捕获到标题与正文。
    """
    for name, button in (
        ("warning", QMessageBox.StandardButton.Ok),
        ("information", QMessageBox.StandardButton.Ok),
        ("critical", QMessageBox.StandardButton.Ok),
    ):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, _b=button, **k: _b))


def test_main_window_starts_with_empty_database(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    window = MainWindow(context.desktop)
    assert window.navigation.count() == 4
    assert window.home_recent_notice.text() == "暂无对标记录"
    assert not window.home_start_evaluation.isEnabled()
    assert not window.home_empty_start.isEnabled()
    assert window.home_compatibility_notice.text() == FORMAL_EVALUATION_INSTALLATION_MESSAGE
    window.navigate("records")
    assert not window.record_empty_action.isEnabled()
    window.close()
    context.database.dispose()


@pytest.mark.parametrize("layout", ["source", "installed", "portable"])
def test_f1_opens_the_offline_manual_and_quick_start(tmp_path, monkeypatch, layout):
    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    window = MainWindow(context.desktop)
    manual_path = locate_user_manual()
    assert manual_path is not None
    quick_start = "安装与快速开始.md"
    if layout != "source":
        executable_root = tmp_path / "应用"
        bundle = executable_root / "_internal"
        doc_folder = (executable_root if layout == "installed" else bundle) / "文档"
        doc_folder.mkdir(parents=True)
        for name in (manual_path.name, quick_start):
            (doc_folder / name).write_bytes((manual_path.parent / name).read_bytes())
        manual_path = doc_folder / manual_path.name
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
        monkeypatch.setattr(sys, "executable", str(executable_root / "UEBench.exe"))
    try:
        window.show()
        window.activateWindow()
        application.processEvents()
        QTest.keyClick(window, Qt.Key.Key_F1)
        application.processEvents()
        help_dialog = next(dialog for dialog in window.findChildren(QDialog)
                           if dialog.isVisible() and dialog.windowTitle() == "使用帮助")
        button = next(button for button in help_dialog.findChildren(QPushButton)
                      if button.text() == "打开用户手册")
        button.click()
        application.processEvents()
        manual_dialog = next(dialog for dialog in window.findChildren(QDialog)
                             if dialog.isVisible() and dialog.windowTitle() == "用户手册")
        content = manual_dialog.findChild(QTextBrowser)
        assert Path(content.source().toLocalFile()) == manual_path
        assert "单位产品能耗限额评价软件用户手册" in content.toPlainText()
        assert f'href="{quick_start}"' in content.toHtml()
        assert 'href="#附录指标试算的特定填报要求"' in content.toHtml()
        content.anchorClicked.emit(QUrl("#附录指标试算的特定填报要求"))
        assert content.textCursor().block().text() == "附录：指标试算的特定填报要求"
        assert content.verticalScrollBar().value() > 0
        content.anchorClicked.emit(QUrl(quick_start))
        assert Path(content.source().toLocalFile()) == manual_path.with_name(quick_start)
        assert "安装与快速开始" in content.toPlainText()
        content.backward()
        assert Path(content.source().toLocalFile()) == manual_path
        manual_dialog.close()
    finally:
        window.close()
        context.database.dispose()


def test_main_window_lists_published_standard(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    context.standards.install(make_standard())
    window = MainWindow(context.desktop)
    window.refresh_all()
    assert window.standard_table.rowCount() == 1
    # 库里“有”这个标准 ≠ 软件“正式支持评价”这个标准（RS05 §三）：标准库照旧列出它，
    # 但「新建评价」下拉框一个都不提供，可评价性由独立的支持状态列承载。
    assert window.eval_standard.count() == 0
    assert window.eval_standard.currentData() is None
    assert window.standard_table.item(0, 4).text() == "未开放"
    window.navigation.setCurrentRow(1)
    assert window.pages.currentIndex() == 1
    window.standard_table.selectRow(0)
    window.refresh_standard_detail()
    assert window.standard_indicator_table.rowCount() == 0
    assert window.standard_indicator_table.isHidden()
    assert "仅供查阅" in window.standard_confirmation_label.text()
    assert "本机已安装，来源未登记" in window.standard_metadata.text()
    assert window.standard_technical_details.isHidden()
    window.standard_technical_toggle.click()
    assert not window.standard_technical_details.isHidden()
    assert make_standard().source_sha256 in window.standard_technical_details.text()
    window.close()
    context.database.dispose()


def test_record_request_can_be_loaded_for_copy_or_recalculation(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    context.standards.install(standard)
    # 重新评价属于正式评价入口，因此该标准必须在正式评价范围内。
    _in_formal_scope(monkeypatch, standard.id)
    request = EvaluationRequest(
        evaluation_date=standard.effective_date,
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="15", unit="kgce/t")},
        notes="回归测试备注",
    )
    context.evaluation_service.evaluate(request)
    window = MainWindow(context.desktop)
    assert window.eval_standard.findData(standard.id) >= 0
    window.refresh_records()
    assert window._load_request_into_form(request)
    assert window.eval_standard.currentData() == standard.id
    assert window.eval_product.currentData() == "product"
    assert window.eval_inputs.item(0, 2).text() == "15"
    # 「备注」输入已从普通界面移除；但历史记录的 notes 必须仍能原样载入并再次保存。
    assert _exposed_note_inputs(window) == []
    reloaded = window._collect_request()
    assert reloaded.notes == "回归测试备注"
    window.calculate_evaluation(reloaded)
    assert window.last_result_id is not None
    assert context.application.get_evaluation(window.last_result_id)[0].notes == "回归测试备注"
    window.close()
    context.database.dispose()


def test_record_of_out_of_scope_standard_cannot_be_re_evaluated(
    tmp_path: Path, monkeypatch
) -> None:
    """RS05 §三：正式评价范围之外的标准不得经“基于此记录重新评价”回到正式评价。

    记录本身是**存量数据**：旧版本会为范围外标准写下正式记录，新版本必须保留它可查看，
    但不允许借它重新进入正式评价。因此这里直接把记录写进仓储（见 ``_seed_legacy_record``），
    而不是经已加门槛的 ``evaluate``。
    """

    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    context.standards.install(standard)
    request = EvaluationRequest(
        evaluation_date=standard.effective_date,
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="15", unit="kgce/t")},
    )
    assert evaluation_support.supports_formal_evaluation(standard.id) is False
    _seed_legacy_record(context, request)
    window = MainWindow(context.desktop)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )
    window.refresh_records()
    window.record_table.selectRow(0)
    window.recalculate_selected_record()

    # 拒绝：没有进入表单、没有切换页面、没有生成新的结果。
    assert warnings, "被拒绝的重新评价必须给出明确原因"
    assert FORMAL_EVALUATION_UNSUPPORTED_LABEL in warnings[0]
    assert window.eval_standard.currentData() is None
    assert window.last_result_id is None
    assert window.navigation.currentRow() != 2
    window.close()
    context.database.dispose()


def test_result_view_shows_grade_count_without_overall_grade(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    context.standards.install(standard)
    # 本用例覆盖的是「结果页等级计数」，不是范围；结果页需要一次**正式**评价，因此把夹具
    # 标准显式放进注册表（RS05 §三）。否则 evaluate 会被范围门槛拒绝，界面转而弹出真正的
    # 模态错误框——在 offscreen 下会永久阻塞事件循环（旧行为里没有这条拒绝路径）。
    _in_formal_scope(monkeypatch, standard.id)
    window = MainWindow(context.desktop)
    monkeypatch.setattr("uebench.ui.main_window.QMessageBox.information", lambda *args, **kwargs: None)
    request = EvaluationRequest(
        evaluation_date=standard.effective_date,
        standard_id=standard.id,
        product_id="product",
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="20", unit="kgce/t")},
    )
    window.calculate_evaluation(request)
    assert "2级 1 项" in window.eval_summary.text()
    assert "不生成总体等级" in window.eval_summary.text()
    window.close()
    context.database.dispose()

def test_duplicate_product_names_show_indicator_hint(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    duplicate = standard.products[0].model_copy(deep=True)
    duplicate.id = "product-2"
    duplicate.name = standard.products[0].name
    duplicate.indicators[0].id = "energy-2"
    duplicate.indicators[0].name = "单位产品电耗"
    standard.products.append(duplicate)
    context.standards.install(standard)
    # 产品选择控件属于正式评价路径，标准必须在正式评价范围内。
    _in_formal_scope(monkeypatch, standard.id)
    window = MainWindow(context.desktop)
    labels = [window.eval_product.itemText(index) for index in range(window.eval_product.count())]
    assert any("测试产品（指标：单位产品能耗）" == label for label in labels)
    assert any("测试产品（指标：单位产品电耗）" == label for label in labels)
    assert [window.eval_product.itemData(index) for index in range(window.eval_product.count())] == ["product", "product-2"]
    window.close()
    context.database.dispose()
def test_future_standard_calculation_is_preview_only(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    future = make_standard(standard_id="gb-00004-2027", standard_number="GB 00004-2027").model_copy(update={
        "effective_date": date(2027, 1, 1),
    })
    context.standards.install(future)
    window = MainWindow(context.desktop)
    monkeypatch.setattr("uebench.ui.main_window.QMessageBox.information", lambda *args, **kwargs: None)
    request = EvaluationRequest(
        evaluation_date=date(2026, 9, 1),
        standard_id=future.id,
        product_id="product",
        selection_mode=StandardSelectionMode.FUTURE,
        input_mode=InputMode.DIRECT,
        inputs={"actual": InputValue(value="20", unit="kgce/t")},
    )
    window.calculate_evaluation(request)
    assert window.last_result_id is None
    assert context.application.list_recent_evaluations() == []
    assert window.eval_results.rowCount() == 1
    window.close()
    context.database.dispose()

def test_settings_page_hides_package_management_details_by_default(tmp_path: Path, monkeypatch) -> None:
    from uebench.application.trial_provenance import TrialBuildIdentity
    monkeypatch.setattr("uebench.ui.main_window.current_trial_build", lambda: TrialBuildIdentity(
        kind="embedded", product_version="0.2.0", source_commit="1" * 40,
        build_time_utc="2026-12-01T00:00:00Z", candidate_id="rc-1234567"))
    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    entry = PackageHistoryEntry(
        package_id="pkg-history",
        data_version="2026.10-published.4",
        package_mode="full",
        issued_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
        installed_at=datetime(2026, 9, 2, 12, 34, 56, tzinfo=timezone.utc),
        parent_package_id=None,
        standard_count=48,
        rule_count=900,
        package_sha256="a" * 64,
    )
    context.application.list_package_history = lambda limit=50: [entry]
    window = MainWindow(context.desktop)
    assert [window.navigation.item(i).text() for i in range(window.navigation.count())] == [
        "首页", "标准库", "新建对标", "对标记录"
    ]
    window.navigate("settings")
    page = window.settings_page
    assert page.standard_library_version_value.text() == "2026.10-published.4"
    assert page.findChild(QLabel, "settingsCandidateId").text() == "rc-1234567"
    assert page.advanced_content.isHidden()
    assert page.advanced_toggle.text() == "高级"
    assert [button.text() for button in page.advanced_content.findChildren(QPushButton)] == [
        "打开数据目录", "查看诊断信息", "复制诊断信息", "查看标准包安装记录"
    ]
    assert not hasattr(window, "package_history_table")
    assert not hasattr(window, "audit_table")
    all_text = "\n".join(widget.text() for widget in window.findChildren(QLabel))
    assert page.create_backup_button.text() == "备份数据库"
    assert page.restore_backup_button.text() == "从备份恢复数据库"
    assert "恢复会替换当前数据库" in all_text and "试算文件需单独复制" in all_text
    assert "标准库、导入文件和日志" in all_text and "已归集试算和录入草稿" in all_text
    assert "安装标准包" not in all_text
    assert "扫描标准包" not in all_text
    assert "package_id" not in all_text
    assert "SHA-256" not in all_text
    window.close()
    context.database.dispose()
def test_standard_library_shows_pending_standard_in_chinese(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    pending = make_standard(standard_id="gb-00005-2027", standard_number="GB 00005-2027").model_copy(update={
        "title": "待确认产品单位产品能源消耗限额",
        "publication_status": PublicationStatus.DRAFT,
        "effective_date": date(2027, 1, 1),
    })
    pending.products[0].indicators[0].notes = ["requires_independent_review"]
    context.standards.install(pending)
    window = MainWindow(context.desktop)
    assert window.standard_table.rowCount() == 1
    # 「标准状态」只描述标准文档本身的效力；软件能否正式评价由独立列承载。
    assert window.standard_table.item(0, 2).text() == "待确认"
    assert window.standard_table.item(0, 4).text().splitlines()[0] == "未开放"
    window.standard_table.selectRow(0)
    # 未重新梳理的标准只能如实显示 Owner 确认的「适用范围尚待整理」，不得由界面代写范围文字；
    # 该文字本身已点名「适用范围」，不再重复字段名前缀。
    assert window.standard_detail_label.text() == "适用范围尚待整理"
    # 普通标准库不再有「适用条件/说明」列：条件文字与规则里的内部备注代码都不再展示。
    indicator_headers = [
        window.standard_indicator_table.horizontalHeaderItem(column).text()
        for column in range(window.standard_indicator_table.columnCount())
    ]
    assert "适用条件/说明" not in indicator_headers
    assert window.standard_indicator_table.rowCount() == 0
    assert window.standard_indicator_table.isHidden()
    library_text = " ".join(
        [window.standard_detail_label.text(), window.standard_confirmation_label.text()]
    )
    assert "requires_independent_review" not in library_text
    assert "需独立复核后使用" not in library_text
    window.close()
    context.database.dispose()


def test_evaluation_hides_date_and_project_and_uses_mode_buttons(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    context.standards.install(standard)
    _in_formal_scope(monkeypatch, standard.id)
    window = MainWindow(context.desktop)
    assert not window.eval_date.isVisible()
    assert not window.eval_project.isVisible()
    assert not window.eval_standard.isEditable()
    assert window.eval_standard_open.text() == "查看标准原文"
    # 下拉框要能完整读出“编号 + 名称”；右侧状态文字只在需要提示时才出现。
    assert window.eval_standard.itemText(0) == f"{standard.number} {standard.title}"
    assert window.eval_standard.minimumWidth() >= 360
    # 版本下拉框已经说明选择方式（“当前有效标准（自动）”）；右侧不再重复一句「当前有效」。
    assert window.eval_standard_status.text() == ""
    assert window.eval_support_label.text() == "正式评价"
    # 「四、标准依据」里不再有重复的「查看标准原文」；页面顶部统一入口保留。
    assert VIEW_OFFICIAL_SOURCE_BUTTON_TEXT not in [
        button.text() for button in window.evaluation_editor("gb-29446-2019").result_section.findChildren(QPushButton)
    ]
    assert window.eval_standard_open.text() == VIEW_OFFICIAL_SOURCE_BUTTON_TEXT
    window.detail_mode_button.click()
    assert window.eval_mode.currentData() == InputMode.DETAIL.value
    window.direct_mode_button.click()
    assert window.eval_mode.currentData() == InputMode.DIRECT.value
    window.close()
    context.database.dispose()


def test_rule_declared_product_selection_cascades_and_keeps_product_id(tmp_path: Path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    standard = make_standard()
    standard.selection_schema = [
        SelectionLevel(key="product_category", label="产品类别"),
        SelectionLevel(key="product_spec", label="产品规格/工序"),
    ]
    standard.products[0].selection_values = {
        "product_category": "类别A",
        "product_spec": "规格A",
    }
    second = standard.products[0].model_copy(deep=True)
    second.id = "product-2"
    second.name = "产品B"
    second.indicators[0].id = "energy-2"
    second.selection_values = {
        "product_category": "类别B",
        "product_spec": "规格B",
    }
    standard.products.append(second)
    context.standards.install(standard)
    # 选择控件属于正式评价路径，标准必须在正式评价范围内。
    _in_formal_scope(monkeypatch, standard.id)
    window = MainWindow(context.desktop)

    assert [level.label for level, _combo in window.selection_widgets] == ["产品类别", "产品规格/工序"]
    category, specification = [combo for _level, combo in window.selection_widgets]
    assert [category.itemText(i) for i in range(category.count())] == ["类别A", "类别B"]
    assert [specification.itemText(i) for i in range(specification.count())] == ["规格A"]
    category.setCurrentIndex(category.findData("__value__:类别B"))
    assert [specification.itemText(i) for i in range(specification.count())] == ["规格B"]
    assert window.eval_product.currentData() == "product-2"
    window.close()
    context.database.dispose()


def test_new_evaluation_offers_no_version_scope_selector(tmp_path: Path, monkeypatch) -> None:
    """ECQ-RS05 M2 §四：普通用户不再看到“当前 / 历史 / 未来”评价模式选择。

    新建评价只展示**正式可评价**的当前标准；版本范围选择控件必须消失，
    但标准选择本身、官方来源入口与支持状态照旧。
    """

    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    supported = make_standard(standard_id="gb-29446-2019", standard_number="GB 29446-2019")
    unrelated = make_standard()
    context.standards.install(supported)
    context.standards.install(unrelated)
    _in_formal_scope(monkeypatch, supported.id)
    window = MainWindow(context.desktop)

    assert not hasattr(window, "eval_selection_mode"), "不得再向普通用户提供版本范围选择"
    assert window.eval_standard.count() == 1
    assert window.eval_standard.currentData() == supported.id
    item_text = window.eval_standard.itemText(0)
    assert "GB 29446-2019" in item_text
    for removed in ("历史标准", "尚未实施", "仅预览", "当前有效标准（自动）"):
        assert removed not in item_text
    window.close()
    context.database.dispose()


def test_new_evaluation_is_disabled_when_no_formally_evaluable_standard(
    tmp_path: Path, monkeypatch
) -> None:
    """§四：没有正式可评价标准时禁用新评价并给出可执行说明，绝不“空选择仍可计算”。"""

    application = QApplication.instance() or QApplication([])
    context = create_isolated_context(tmp_path / "appdata")
    # 只装一个范围外标准：标准库里有它，但它不是正式评价对象。
    context.standards.install(make_standard())
    window = MainWindow(context.desktop)
    window.navigation.setCurrentRow(2)
    application.processEvents()

    assert window.eval_standard.count() == 0
    assert window.eval_standard.currentData() is None
    assert window.calculate_button.isEnabled() is False
    assert window.home_start_evaluation.isEnabled() is False
    assert not window.evaluation_readiness_notice.isHidden()
    assert "请安装完整的新版本" in window.evaluation_readiness_notice.text()
    assert window.eval_standard_status.isHidden()

    # 首页入口同样给出可执行动作，而不是留下一个空下拉框。
    information: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(lambda _parent, _title, message: information.append(message) or QMessageBox.StandardButton.Ok),
    )
    window.start_formal_evaluation()
    assert information and "请安装完整的新版本" in information[0]
    assert window.navigation.currentRow() == 2  # 没有带任何标准进入新建评价

    window.close()
    context.database.dispose()


def test_backup_failure_shows_a_chinese_message_and_never_says_done(
    tmp_path: Path, monkeypatch
) -> None:
    """H03：创建备份失败必须有中文失败提示，且**绝不**显示“备份完成”。

    ``PermissionError``（磁盘写保护 / 目标目录只读 / 文件被占用）在英文系统上
    ``str(exc)`` 是纯英文的 “Access is denied” / “WinError 5”，直接抛给用户既看不懂
    又会把路径暴露成正文。所以这里同时钉住两件事：正文是稳定的中文，且技术细节
    （WinError / Access is denied / 路径）不出现在用户可见文本里。
    """

    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    window = MainWindow(context.desktop)

    target = tmp_path / "read-only" / "uebench-20261007.uebackup"
    monkeypatch.setattr(
        "uebench.ui.main_window.QFileDialog.getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(target), "")),
    )

    critical: list[tuple[str, str]] = []
    information: list[tuple[str, str]] = []

    def _capture(bucket: list[tuple[str, str]]):
        def _show(_parent, title, message):
            bucket.append((title, message))
            return QMessageBox.StandardButton.Ok

        return staticmethod(_show)

    monkeypatch.setattr(QMessageBox, "critical", _capture(critical))
    monkeypatch.setattr(QMessageBox, "information", _capture(information))

    def _denied(_path):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(context.application, "create_backup", _denied)
    window.create_backup()

    assert information == []  # 失败绝不能显示“备份完成”
    assert critical == [
        ("备份失败", "创建备份失败：无法写入所选位置，请检查磁盘空间与文件权限，或更换保存位置后重试。")
    ]
    message = critical[0][1]
    assert any("\u4e00" <= char <= "\u9fff" for char in message)
    for technical in ("Access is denied", "WinError", "PermissionError", str(target)):
        assert technical not in message

    # 备份后端**自带中文原因**时如实保留，仍然是同一条中文失败提示格式。
    critical.clear()

    def _conflict(_path):
        raise BackupValidationError("目标位置已被同名备份占用")

    monkeypatch.setattr(context.application, "create_backup", _conflict)
    window.create_backup()

    assert information == []
    assert critical == [("备份失败", "创建备份失败：目标位置已被同名备份占用")]

    window.close()
    context.database.dispose()


def test_backup_success_still_reports_completion(tmp_path: Path, monkeypatch) -> None:
    """H03 反向：备份成功路径不受影响，仍然显示“备份完成”（不把成功吞成静默）。"""

    application = QApplication.instance() or QApplication([])
    context = create_context(tmp_path / "appdata")
    window = MainWindow(context.desktop)

    target = tmp_path / "uebench-20261007.uebackup"
    monkeypatch.setattr(
        "uebench.ui.main_window.QFileDialog.getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(target), "")),
    )
    information: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(
            lambda _parent, title, message: information.append((title, message))
            or QMessageBox.StandardButton.Ok
        ),
    )

    window.create_backup()

    assert target.exists()  # 真的写出了备份文件
    assert len(information) == 1 and information[0][0] == "备份完成"
    assert str(target) in information[0][1] and "另行复制项目的试算 JSON" in information[0][1]
    assert "标准库、导入文件和日志" in information[0][1] and "不含试算和录入草稿" in information[0][1]

    window.close()
    context.database.dispose()
