"""从签名库启动真实主窗口，并验证候选试算和历史导出的内容。"""

from decimal import Decimal
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from docx import Document
from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFileDialog, QLabel, QLineEdit, QPushButton

from uebench.application.industry_benchmark import STANDARDS, adapter_for, context_fields
from uebench.application.package_reconciliation import ReconciliationAction
from uebench.bootstrap import create_context
from uebench.main import configure_application_font, reconcile_standard_package
from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog
from uebench.ui.main_window import create_main_window
from uebench.ui.numeric_feedback import DecimalField
from uebench.ui.result_checks import quantity_check
from uebench.ui.standard_editors import DesktopStandardAdapter, StandardRequirements
from uebench.ui.standard_ui import _ADAPTERS, standard_adapter
from uebench.ui.wheel_safe_combo import WheelSafeComboBox


_ROOT = Path(__file__).resolve().parents[1]
_PACKAGE_DIRECTORY = _ROOT / "release" / "standard-packages"
_VERIFYING_KEY = _ROOT / "src" / "uebench" / "resources" / "update_public_key.pem"


@pytest.fixture(scope="module")
def qt_application():
    application = QApplication.instance() or QApplication([])
    configure_application_font(application)
    return application


@pytest.fixture
def desktop(qt_application, tmp_path, monkeypatch):
    monkeypatch.setenv("UEBENCH_DATA_DIR", str(tmp_path / "appdata"))
    context = create_context(
        public_key_path=_VERIFYING_KEY,
        enforce_standard_library_readiness=True,
    )
    try:
        outcome = reconcile_standard_package(context, _PACKAGE_DIRECTORY)
        pin = json.loads((_PACKAGE_DIRECTORY / "PIN.json").read_text(encoding="utf-8"))
        assert outcome is not None
        assert outcome.action == ReconciliationAction.INSTALL and outcome.executed, outcome
        assert outcome.standards_installed == pin["standard_count"]
        assert outcome.installed.package_sha256 == pin["sha256"]
        window = create_main_window(context)
        try:
            window.show()
            QApplication.processEvents()
            yield window
        finally:
            window.close()
    finally:
        context.database.dispose()


def _click(widget):
    assert widget.isVisible() and widget.isEnabled()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def _button(parent, text):
    return next(widget for widget in parent.findChildren(QPushButton) if widget.text() == text and widget.isVisible())


def _fill(editor, value):
    editor.setFocus()
    QTest.keyClicks(editor, value)
    assert editor.text() == value


def _fill_named(parent, name, value):
    editor = next(widget for widget in parent.findChildren(QLineEdit) if widget.accessibleName() == name)
    _fill(editor, value)


def _interact_with_modal(button, expected_type, interact):
    visited = []
    errors = []

    def visit():
        modal = QApplication.activeModalWidget()
        try:
            assert isinstance(modal, expected_type), f"预期对话框为 {expected_type.__name__}，实际为 {modal}"
            visited.append(modal)
            interact(modal)
        except BaseException as error:
            errors.append(error)
        finally:
            if modal is not None:
                modal.reject()

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(visit)
    timer.start(0)
    _click(button)
    timer.stop()
    if errors:
        raise errors[0]
    assert visited, "点击后未进入应有对话框"


def test_home_trials_open_searchable_test_catalogue_and_preserve_formal_route(desktop):
    _click(desktop.home_task_buttons["trials"])
    assert desktop.standard_library_title.text() == "行业指标试算"
    assert desktop.standard_trial_notice.isVisible()
    assert "不生成正式对标记录" in desktop.standard_trial_notice.text()
    assert desktop.standard_table.rowCount() == 62
    assert {desktop.standard_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            for row in range(desktop.standard_table.rowCount())} == set(STANDARDS)

    # 搜索唯一标准即可直接试算，无需先打开详情。
    _fill(desktop.standard_search, "GB 31823-2021")
    assert desktop.standard_table.rowCount() == 1
    assert desktop.standard_table.item(0, 4).text().splitlines()[0] == "指标试算"
    assert desktop.standard_library_evaluate_button.isHidden()
    def verify_trial(dialog):
        assert dialog.standard.id == "gb-31823-2021"

    _interact_with_modal(desktop.standard_library_trial_button, IndustryDialog, verify_trial)
    detail = desktop.standard_library_detail_button
    detail.setFocus()
    QTest.keyClick(detail, Qt.Key.Key_Space)
    assert desktop.pages.currentWidget() is desktop.page_widgets["standard_detail"]
    assert desktop.industry_button.text() == "开始试算"
    assert desktop.industry_button.property("role") == "primary"
    _click(_button(desktop, "返回标准库"))
    assert desktop.standard_search.text() == "GB 31823-2021"
    assert desktop.standard_table.rowCount() == 1

    _click(desktop.standard_all_button)
    assert desktop.standard_library_title.text() == "标准库"
    assert desktop.standard_trial_notice.isHidden()
    assert desktop.standard_table.rowCount() == 65
    assert all("定义：" not in desktop.standard_table.item(row, 4).text() for row in range(65))
    _fill(desktop.standard_search, "GB 21341-2022")
    assert desktop.standard_table.item(0, 4).text() == "指标试算"
    _click(desktop.standard_library_detail_button)
    assert "已安装标准包 · 2026.11-published.3" in desktop.standard_metadata.text()
    assert "九种产品" in desktop.standard_detail_label.text()
    assert "独立试算规则" in desktop.standard_confirmation_label.text()
    assert desktop.standard_indicator_table.rowCount() > 10
    assert "8050" in desktop.standard_indicator_table.item(0, 3).text()
    assert "98%" in desktop.standard_requirements_basis.text()
    assert desktop.standard_official_status.isHidden()
    assert desktop.standard_official_button.text() == "查看标准原文"
    _click(_button(desktop, "返回标准库"))
    desktop.standard_search.clear()
    _fill(desktop.standard_search, "GB 21345-2024")
    _click(desktop.standard_library_detail_button)
    assert "随软件提供的预览定义" in desktop.standard_metadata.text()
    _click(_button(desktop, "返回标准库"))
    desktop.standard_search.clear()
    _fill(desktop.standard_search, "GB 29447-2022")
    _click(desktop.standard_library_detail_button)
    assert "随软件提供的旧版目录" in desktop.standard_metadata.text()
    _click(_button(desktop, "返回标准库"))
    assert "2027-01-01" in desktop.standard_table.item(0, 2).text()
    assert "GB 29447-2026" in desktop.standard_table.item(0, 2).text()
    desktop.standard_search.clear()
    _fill(desktop.standard_search, "GB 47834")
    assert desktop.standard_table.rowCount() == 0
    assert any("设备能效（如 GB 47834—2026）" in label.text()
               for label in desktop.page_widgets["standards"].findChildren(QLabel))
    desktop.standard_search.clear()
    _fill(desktop.standard_search, "GB 16780-2021")
    assert desktop.standard_library_trial_button.text() == "开始试算"
    assert desktop.standard_library_trial_button.property("role") == "secondary"
    assert desktop.standard_library_trial_button.isEnabled()
    _click(desktop.standard_library_evaluate_button)
    assert desktop.pages.currentWidget() is desktop.page_widgets["evaluation"]
    assert desktop.eval_standard.currentData() == "gb-16780-2021"


def test_new_trial_adapter_is_used_by_standard_library(desktop, monkeypatch):
    standard = desktop.context.standards.get_published("gb-21342-2025").model_copy(update={
        "id": "gb-99999-2026",
        "number": "GB 99999-2026",
        "title": "试算产品单位产品能源消耗限额",
        "version": "2026",
        "standard_family_id": None,
        "products": [],
        "coke_rule_parameters": None,
        "supersedes": [],
    })
    desktop.context.standards.install(standard)

    class TrialDialog(QDialog):
        def __init__(self, selected_standard, writer, parent):
            super().__init__(parent)
            self.selected_standard = selected_standard
            self.writer = writer

    monkeypatch.setitem(_ADAPTERS, standard.id, DesktopStandardAdapter(
        trial_dialog=TrialDialog,
        requirements=lambda _standard: StandardRequirements("已登记的试算说明"),
    ))

    _click(desktop.home_task_buttons["standards"])
    _fill(desktop.standard_search, standard.number)
    table = desktop.standard_table
    assert table.rowCount() == 1
    position = table.visualItemRect(table.item(0, 0)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert desktop.standard_requirements_notice.text() == "已登记的试算说明"
    assert not desktop.standard_evaluate_button.isEnabled()

    def verify_registered_dialog(dialog):
        assert dialog.selected_standard.id == standard.id
        assert dialog.writer is desktop.context.word_report_writer

    _interact_with_modal(desktop.industry_button, TrialDialog, verify_registered_dialog)


def test_registered_industry_windows_calculate_source_boundary_cases(desktop, monkeypatch):
    from .test_industry_benchmark import fill_trial_identity

    monkeypatch.setattr(IndustryDialog, "confirm_discard", lambda *_: True)
    table_base_conditions = {
        "gb-36890-2018": {"decoration": "无", "body": "无", "glaze": "无"},
        "gb-40877-2021": {"blowing": "甩丝"},
    }
    standards = [standard for standard in desktop.context.application.list_library_standards() if standard.id in STANDARDS]
    assert {standard.id for standard in standards} == STANDARDS
    for standard in standards:
        mapping = "GB" + standard.id.removeprefix("gb-")
        cases = json.loads((_ROOT / "standards" / "mappings" / mapping / "cases.json").read_bytes())
        first_by_row = {}
        for case in cases:
            first_by_row.setdefault(case["row"], case)

        dialog = standard_adapter(standard.id).trial_dialog(standard, desktop.context.word_report_writer, desktop)
        try:
            fill_trial_identity(dialog)
            first_row = cases[0]["row"]
            group = next(key for key, rows in dialog.groups.items() if any(row["key"] == first_row for row in rows))
            dialog.product.setCurrentIndex(dialog.product.findData(group))
            assert set(dialog.editors) == {row["key"] for row in dialog.groups[group]}, standard.number
            for row in dialog.groups[group]:
                key = row["key"]
                case = first_by_row[key]
                actual, count, _, _ = dialog.editors[key]
                actual.setText(case["value"])
                if count is not None:
                    count.setText(case.get("count", row["count_base"]))
                conditions = case.get("conditions", table_base_conditions.get(standard.id, {}))
                if shares := dialog.share_inputs[key]:
                    shares.use_percent.setChecked(True)
                for name, value in conditions.items():
                    editor = dialog.conditions[key][name]
                    if isinstance(editor, QLineEdit):
                        editor.setText(value)
                    else:
                        index = editor.findData(value)
                        assert index >= 0, (standard.number, name, value)
                        editor.setCurrentIndex(index)
            dialog.show()
            QApplication.processEvents()

            def verify(result):
                assert result.record.standard_id == standard.id
                assert result.record.group_key == group
                assert {item.row_key for item in result.record.results} == set(dialog.editors)
                for item, row in zip(result.record.results, dialog.groups[group], strict=True):
                    assert item.row_key == row["key"]
                    expected = first_by_row[item.row_key]["expected"]
                    if criterion := row.get("criterion"):
                        prefix = "未达到" if expected == "超过限额" else "符合"
                        grade = prefix + criterion
                    else:
                        grade = "未达3级" if expected == "超过限额" else f"{expected}级"
                    assert item.grade == grade, (standard.number, item.row_key, item.grade, expected)

            _interact_with_modal(_button(dialog, "计算并查看结果"), ResultDialog, verify)
        except AssertionError as exc:
            raise AssertionError(f"{standard.number} 的试算入口失败：{dialog.error.text()}") from exc
        finally:
            dialog.close()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_registered_industry_forms_audit_every_product_group(desktop):
    standards = {standard.id: standard for standard in desktop.context.application.list_library_standards()
                 if standard.id in STANDARDS}
    assert set(standards) == STANDARDS and len(standards) == 62
    for sid, standard in standards.items():
        adapter = adapter_for(sid)
        dialog = standard_adapter(sid).trial_dialog(standard, desktop.context.word_report_writer, desktop)
        try:
            assert {dialog.product.itemData(i) for i in range(dialog.product.count())} == set(dialog.groups)
            for group, rows in dialog.groups.items():
                dialog.product.setCurrentIndex(dialog.product.findData(group))
                assert set(dialog.editors) == {row["key"] for row in rows}, (sid, group)
                shared_details = {}
                shared_context = {}
                allow_sharing = getattr(adapter, "shared_fields", lambda *_: ())(sid, group)
                for row in rows:
                    key = row["key"]
                    actual, count, switch, detail = dialog.editors[key]
                    assert actual.accessibleName() == f"{row['metric']}（{row['unit']}）"
                    actual.setText("错误")
                    assert actual.accessibleName() in actual.error_label.text()
                    valid = max(Decimal(0), Decimal(row.get("minimum_actual", "0")))
                    actual.setText(str(valid))
                    assert not actual.error_label.text(), (sid, key)
                    assert bool(count) == ("extra_per_count" in row)
                    expected_detail = dict(adapter.fields(sid, key))
                    expected_context = dict(context_fields(adapter, sid, key))
                    derived = dialog.derived_inputs[key]
                    assert set(detail) | set(derived) == set(expected_detail)
                    assert not set(detail) & set(derived)
                    assert set(dialog.conditions[key]) == set(expected_context)
                    switch.setChecked(bool(expected_detail))
                    for kind, editors, labels in (
                        ("detail", detail, expected_detail), ("context", dialog.conditions[key], expected_context),
                    ):
                        provide_options = getattr(adapter, f"{kind}_options", lambda *_: ())
                        for name, editor in editors.items():
                            if kind == "detail":
                                slot = name if name in allow_sharing else (key, name)
                                assert editor is shared_details.setdefault(slot, editor), (sid, group, name)
                            if kind == "context":
                                slot = (name, labels[name])
                                assert editor is shared_context.setdefault(slot, editor), (sid, group, name)
                            options = provide_options(sid, key, name)
                            if options:
                                assert isinstance(editor, WheelSafeComboBox)
                                assert [(editor.itemData(i), editor.itemText(i)) for i in range(editor.count())] == list(options)
                                assert editor.currentIndex() == -1
                            else:
                                assert isinstance(editor, DecimalField)
                    for sources, _ in derived.values():
                        assert set((sources,) if isinstance(sources, str) else sources) <= set(expected_context)
                    positive = [Decimal(value) for value in row["limits"] if value is not None and Decimal(value) > 0]
                    value = max(positive) if positive else Decimal(1)
                    assert not quantity_check(value, row["limits"], row["unit"], "核对录入单位")
                    prompt = quantity_check(value * 1000, row["limits"], row["unit"], "核对录入单位")
                    assert bool(prompt) == bool(positive), (sid, key)
                    if prompt:
                        assert row["unit"] in prompt and "核对录入单位" in prompt
                assert len(set(shared_details.values())) == len(shared_details), (sid, group)
                assert len(set(shared_context.values())) == len(shared_context), (sid, group)
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        finally:
            dialog.close()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize(("standard_number", "product", "expected"), [
    ("GB 36888-2018", "预拌混凝土", [
        ("单位产品生产能耗", Decimal("0.8"), "kgce/m³", "3级"),
        ("单位产品运输能耗", Decimal("2.65"), "kgce/m³", "2级"),
    ]),
    ("GB 38263-2019", "硅酸钙板", [
        ("单位产品综合能耗", Decimal("93"), "kgce/m³", "2级"),
    ]),
])
def test_trial_from_library_to_json_history_and_word(
    desktop, tmp_path, monkeypatch, standard_number, product, expected,
):
    record_path = tmp_path / "指标试算.json"
    report_path = tmp_path / "历史试算导出.docx"

    # 只替换系统文件选择框的路径选择，保留真实保存、回读和 Word 写入。
    def save_path(_parent, title, _suggested_name, file_filter):
        path_by_title = {"保存试算记录": record_path, "导出试算结果": report_path}
        return str(path_by_title[title]), file_filter

    def open_path(_parent, title, _directory, file_filter):
        assert title == "打开试算记录"
        return str(record_path), file_filter

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(save_path))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(open_path))

    _click(desktop.home_task_buttons["standards"])
    _fill(desktop.standard_search, standard_number)
    table = desktop.standard_table
    assert table.rowCount() == 1
    assert table.item(0, 0).text() == standard_number
    position = table.visualItemRect(table.item(0, 0)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert standard_number in desktop.standard_detail_title.text()
    assert desktop.pages.currentWidget() is desktop.page_widgets["standard_detail"]

    rendered_result = None

    def verify_and_save(result):
        nonlocal rendered_result
        labels = [label.text() for label in result.findChildren(QLabel)]
        assert any("试算规则未纳入签署标准包" in text for text in labels)
        for metric, value, unit, grade in expected:
            text = f"{product} · {metric}\n{value:.2f} {unit}　{grade}"
            assert text in labels
        rendered_result = labels
        _click(_button(result, "保存试算记录"))
        assert record_path.is_file()

    def reopen_and_export(result):
        assert [label.text() for label in result.findChildren(QLabel)] == rendered_result
        _click(_button(result, "导出报告（Word）"))
        assert report_path.is_file()

    def exercise_trial(trial):
        monkeypatch.setattr(trial, "confirm_discard", lambda *_: True)
        _fill_named(trial, "企业名称（必填）", "Desktop QA")
        _fill_named(trial, "统计期（必填）", "2025")
        if trial.product.count() > 1:
            assert trial.product.currentIndex() == -1
            _click(_button(trial, "计算并查看结果"))
            assert "请先选择" in trial.error.text()
        target = trial.product.findText(product)
        assert target >= 0
        trial.product.setCurrentIndex(target)
        if len(expected) == 2:
            _fill_named(trial, "单位产品生产能耗（kgce/m³）", "0.8")
            _fill_named(trial, "单位产品运输能耗（kgce/m³）", "2.65")
        else:
            detail = next(widget for widget in trial.findChildren(QCheckBox) if widget.text() == "从明细计算单位产品综合能耗")
            QTest.keyClick(detail, Qt.Key.Key_Space)
            assert detail.isChecked()
            _fill_named(trial, "已核定综合能耗总量 E（kgce，寒冷地区先完成适用冬期煤耗修正）", "9300")
            _fill_named(trial, "同品种合格产品折算产量（m³）", "100")
        _interact_with_modal(_button(trial, "计算并查看结果"), ResultDialog, verify_and_save)
        _interact_with_modal(_button(trial, "打开已保存试算"), ResultDialog, reopen_and_export)

    _interact_with_modal(desktop.industry_button, IndustryDialog, exercise_trial)

    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["standard_number"] == standard_number
    assert record["rule_source"] == "bundled_trial"
    assert (record["organization"], record["period"]) == ("Desktop QA", "2025")
    assert len(record["results"]) == len(expected)
    assert [
        (row["metric"], Decimal(row["actual"]), row["unit"], row["grade"])
        for row in record["results"]
    ] == expected

    paragraphs = [paragraph.text for paragraph in Document(report_path).paragraphs]
    assert any(standard_number in paragraph for paragraph in paragraphs)
    assert any("试算规则未纳入签署标准包" in paragraph for paragraph in paragraphs)
    assert "企业名称：Desktop QA" in paragraphs
    assert "统计期：2025" in paragraphs
    for metric, value, unit, grade in expected:
        assert f"{product} · {metric}" in paragraphs
        assert f"{value:.2f} {unit}　{grade}" in paragraphs

def test_home_starts_persistent_workbench_and_saves_exact_task(desktop, monkeypatch, tmp_path):
    from io import BytesIO
    from zipfile import ZipFile

    from openpyxl import Workbook, load_workbook
    from PySide6.QtWidgets import QMessageBox
    from uebench.application.reporting import STATISTICS_SCOPE
    from uebench.application.batch_roster import BatchRoster
    from uebench.ui.batch_entry import BatchFormalDialog
    from uebench.ui.batch_workbench import BatchWorkbench
    from uebench.ui.management_records import ManagementRecordsDialog

    store = desktop._batch_store()
    book = Workbook()
    book.active.append(["企业名称", "标准编号", "统计年度", "统计期内选煤电力消耗量（kW·h）", "统计期内入选原煤量（t）"])
    book.active.append(["宁夏川北选煤有限公司", "GB 29446-2019", "2025", "6720000", "1200000"])
    book.active.append(["宁夏川南水泥有限公司", "GB 16780-2021", "2025"])
    for index in range(3, 31):
        book.active.append([f"宁夏样例企业{index:02}", "GB 21342-2025", "2025"])
    path = tmp_path / "多企业原始数据.xlsx"
    book.save(path)
    target = tmp_path / "批次部分导出.zip"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(target), ""))
    observations = []

    def calculate():
        form = QApplication.activeModalWidget()
        try:
            first = store.rows[0]
            assert isinstance(form, BatchFormalDialog)
            coal = form.editor
            assert coal.gb29446_organization.text() == first.organization
            assert coal.gb29446_year.text() == "2025"
            assert coal.gb29446_scope_toggle.isChecked()
            assert coal.gb29446_scope_details.text() == STATISTICS_SCOPE
            coal.gb29446_coal_type.setCurrentIndex(coal.gb29446_coal_type.findText("炼焦煤"))
            coal.gb29446_process.setCurrentIndex(coal.gb29446_process.findData("重介"))
            assert coal.gb29446_electricity.text() == "6720000"
            assert coal.gb29446_raw_coal.text() == "1200000"
            original_complete = store.complete
            def interrupted_link(*args):
                raise OSError("模拟批次文件暂不可写")
            monkeypatch.setattr(store, "complete", interrupted_link)
            monkeypatch.setattr(QMessageBox, "warning", lambda *_: QMessageBox.StandardButton.Ok)
            form.submit.click()
            saved_key = form.record_key
            assert saved_key and not form.completed
            assert form.submit.text() == "登记本批次结果"
            assert store.get(first.id).state != "已完成"
            monkeypatch.setattr(store, "complete", original_complete)
            form.submit.click()
            assert form.completed
            saved = desktop.context.application.list_ledger_evaluations()
            assert [row.evaluation_id for row in saved] == [saved_key]
            request, result, _ = desktop.context.application.get_evaluation(saved_key)
            assert str(request.inputs["electricity_consumption"].value) == "6720000"
            assert str(result.results[0].actual_value) == "6.272"
        except BaseException as exc:
            observations.append(exc)
            form.done(0)

    def review_and_export(ledger):
        assert ledger.windowTitle() == "企业汇总台账"
        assert ledger.table_model.rowCount() == 30
        assert ledger.coverage.selected_companies == 1
        assert ledger.coverage.missing == 29
        ledger.table.selectRow(0)
        _interact_with_modal(ledger.view_button, QDialog,
                             lambda detail: _click(_button(detail, "返回企业汇总台账")))
        assert QApplication.activeModalWidget() is ledger
        completed = []
        monkeypatch.setattr(ledger, "show_batch_exported", lambda message, file: completed.append((message, file)))

        def confirm_partial(box):
            assert "未取得本批记录 29 项" in box.text()
            _click(_button(box, "仅导出选入记录"))

        _interact_with_modal(ledger.export_button, QMessageBox, confirm_partial)
        assert completed and completed[0][1] == target
        with ZipFile(target) as archive:
            workbook = load_workbook(BytesIO(archive.read("对标汇总.xlsx")), read_only=True)
            try:
                assert len(list(workbook["缺项清单"].values)) == 30
            finally:
                workbook.close()
            document = Document(BytesIO(archive.read("正式记录-0001.docx")))
            assert "未取得本批记录 29 项" in document.paragraphs[0].text

    def exercise(queue):
        assert isinstance(queue, BatchWorkbench)
        _click(queue.import_button)
        assert queue.table.rowCount() == 30
        assert "预填 2 格" in queue.notice.text()
        first, second = store.rows[:2]
        QTimer.singleShot(0, calculate)
        _click(queue.table.cellWidget(0, 5))
        if observations:
            raise observations[0]
        assert queue.selected_id() == second.id
        assert "2级" in store.get(first.id).result
        assert store.get(first.id).record_kind == "正式记录"
        assert store.get(second.id).state == "未开始"
        _interact_with_modal(queue.ledger_button, ManagementRecordsDialog, review_and_export)

    _interact_with_modal(desktop.batch_start, BatchWorkbench, exercise)
    first = store.rows[0]
    assert BatchRoster(store.path).get(first.id).record_key == store.get(first.id).record_key

def test_batch_trial_requires_successful_archive(desktop, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from uebench.application.management_records import load_ledger
    from uebench.ui.batch_workbench import BatchWorkbench

    store = desktop._batch_store()
    standards = desktop.context.application.list_library_standards()
    store.import_text("企业名称\t标准编号\t主要产品\t统计年度\n"
                      "宁夏青舟建材有限公司\tGB 36888-2018\t预拌混凝土\t2025", standards)
    task = store.rows[0]
    errors = []

    def simulate_archive_error(data):
        raise OSError("模拟归集目录不可写")

    def save(result):
        archive = desktop.context.trial_archive
        with monkeypatch.context() as scoped:
            scoped.setattr(archive, "archive", simulate_archive_error)
            scoped.setattr(QMessageBox, "warning", lambda *_: QMessageBox.StandardButton.Ok)
            result.save()
        assert store.get(task.id).state != "已完成"
        assert not result.batch_saved
        result.save()
        assert result.batch_saved

    def enter():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, IndustryDialog)
            assert dialog.organization.text() == task.organization
            assert dialog.period.text() == "2025年"
            assert dialog.product.currentText() == task.product
            _fill_named(dialog, "单位产品生产能耗（kgce/m³）", "0.8")
            _fill_named(dialog, "单位产品运输能耗（kgce/m³）", "2.65")
            _interact_with_modal(_button(dialog, "计算并查看结果"), ResultDialog, save)
        except BaseException as exc:
            errors.append(exc)
            dialog.done(0)

    def exercise(queue):
        QTimer.singleShot(0, enter)
        queue.start_row(task.id)
        if errors:
            raise errors[0]
        saved = store.get(task.id)
        assert saved.state == "已完成"
        assert saved.record_kind == "试算记录"
        rows, issues = load_ledger(desktop.context.application, desktop.context.trial_archive)
        assert not issues
        assert [row.key for row in rows] == [saved.record_key]

    _interact_with_modal(desktop.batch_start, BatchWorkbench, exercise)
