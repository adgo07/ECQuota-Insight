"""RS02 产品生命周期 Gate；业务数学矩阵仍由 RS01 / Numeric Gate 承担。"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton, QTextEdit

from uebench.application import evaluation_support
from uebench.application.evaluation_support import FORMAL_EVALUATION_UNSUPPORTED_LABEL
from uebench.application.official_sources import official_source_url
from tests.support.contexts import create_isolated_context
from uebench.domain.engine import EvaluationEngine
from uebench.domain.models import EvaluationRequest, EvaluationResult, Grade, InputValue, StandardDefinition, StandardSelectionMode
from uebench.application.gb29446 import encode_period_notes
from uebench.ui.main_window import MainWindow
from .test_gb29446 import _request
from .support.standards import make_standard

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/gb29446_record_r2.json"


def standard_r2():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return StandardDefinition.model_validate_json(fixture["rule_snapshot_json"])


def request_r2(standard, electricity="560"):
    request = _request(standard, "炼焦煤", process="重介", electricity=electricity, raw_coal="100")
    request.organization_name = "宁夏测试企业"
    request.notes = encode_period_notes("自定义", "2026年6月", "生命周期测试")
    return request


def normalized(loaded):
    return [json.loads(model.model_dump_json()) for model in loaded]


def raw_state(context, evaluation_id):
    with context.database.engine.connect() as connection:
        row = tuple(connection.execute(text("SELECT * FROM evaluations WHERE evaluation_id=:id"), {"id": evaluation_id}).one())
        audits = connection.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
    return row, audits


def forbidden(*args, **kwargs):
    raise AssertionError("历史只读操作不得运行 Engine / 当前标准查询")


def seed_legacy_record(context, request):
    """直接写入一条**历史**正式记录，模拟 RS05 §三 之前版本留下的范围外记录。

    ``EvaluationService.evaluate`` 现在拒绝范围外标准，但真实用户的数据库里仍存有旧版本
    （把 ``published`` 当可评价）写下的记录——这正是本修复要保护的存量数据。要覆盖“这类
    记录不得经「基于此记录重新评价」回到正式评价”，记录就必须**绕过正式写入口**直接落到
    仓储，而不是靠临时放宽注册表伪造一次正式评价——那恰恰是修复要禁止的行为。
    """
    standard = context.application.get_published_standard(request.standard_id)
    assert standard is not None, f"夹具标准应已安装：{request.standard_id}"
    result = context.application.preview_evaluation(request)
    context.evaluations.save(request, result, standard)
    return result


@pytest.fixture
def lifecycle(tmp_path, qt_app, monkeypatch):
    context = create_isolated_context(tmp_path / "中文数据")
    standard = standard_r2()
    context.standards.install(standard)
    request = request_r2(standard)
    result = context.application.evaluate(request)
    window = MainWindow(context.desktop)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: pytest.fail(str(args)))
    try:
        yield context, window, request, result, standard
    finally:
        window.close()
        context.database.dispose()


def select_record(window, evaluation_id):
    window.refresh_records()
    for row in range(window.record_table.rowCount()):
        if window.record_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == evaluation_id:
            window.record_table.selectRow(row)
            return
    raise AssertionError("记录未出现")


def detail_text(window):
    return window.record_detail_page.result_content.toPlainText() + "\n" + window.record_detail_page.input_content.toPlainText()


def record_trace(window, evaluation_id):
    """同一条记录在仓储里的原始 trace / rule snapshot / 审计数据。

    B1 之后普通界面不再有「技术详情」入口，但这些数据本身必须原样保留。因此断言直接
    落在仓储 / 应用层读回的原始数据上，而不是落在一个已经删除的控件上。
    """

    loaded = window.context.application.get_evaluation(evaluation_id)
    assert loaded is not None, "记录必须存在"
    request, result, snapshot = loaded
    return {
        "evaluation_id": result.evaluation_id,
        "standard_version": snapshot.version,
        "rule_revision": snapshot.rule_revision,
        "numeric_contract_version": result.numeric_contract_version,
        "numeric_profile_id": result.numeric_profile_id,
        "calculator_version": result.calculator_version,
        "numeric_behavior_version": result.numeric_behavior_version,
        "rule_snapshot_sha256": result.rule_snapshot_sha256,
        "source_sha256": snapshot.source_sha256,
        "request_json": request.model_dump_json(),
        "result_json": result.model_dump_json(),
        "snapshot_json": snapshot.model_dump_json(),
        "audit_count": len(window.context.application.list_audit(500)),
    }


def install_r3(context, standard):
    r3 = standard.model_copy(deep=True, update={"rule_revision": 3, "title": "选煤 电力消耗限额"})
    r3.products[0].name = "测试新版煤种名称"
    r3.products[0].indicators[0].thresholds.level_1.value = "6.5"
    r3.source_file = "r3.pdf"
    source = context.paths.standards / r3.source_file
    source.write_bytes(b"test r3 PDF")
    r3.source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    for product in r3.products:
        for indicator in product.indicators:
            for reference in indicator.source_references:
                reference.source_file = r3.source_file
                reference.source_sha256 = r3.source_sha256
                reference.note = "仅供测试的新版依据"
    context.standards.install(r3)
    return r3


# A. 通用 Record Lifecycle


@pytest.fixture(autouse=True)
def _silence_message_boxes(monkeypatch):
    """No modal box may ever block a headless run.

    Phase 7 added rejection paths that call ``QMessageBox.warning`` (standard
    outside the formal evaluation scope, no registered official source, source
    hash mismatch, record cannot be re-evaluated).  A real modal box runs a
    nested Qt event loop, which hangs pytest indefinitely.  Neutralise all three
    statics here; a test that needs to assert a dialog re-patches the specific
    static inside itself, so its expectation still holds.
    """
    for _name in ("warning", "information", "critical"):
        monkeypatch.setattr(
            QMessageBox, _name, staticmethod(lambda *a, **k: QMessageBox.Ok)
        )
    yield

def test_frozen_r2_historical_json_remains_deserializable():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    models = [EvaluationRequest, EvaluationResult, StandardDefinition]
    keys = ["request_json", "result_json", "rule_snapshot_json"]
    parsed = [model.model_validate_json(fixture[key]) for model, key in zip(models, keys)]
    assert parsed[0].standard_id == parsed[1].standard_id == parsed[2].id
    assert parsed[1].rule_revision == parsed[2].rule_revision == 2


def test_save_get_roundtrip_and_frozen_fixture_storage(lifecycle):
    context, _window, request, result, standard = lifecycle
    assert normalized(context.application.get_evaluation(result.evaluation_id)) == normalized((request, result, standard))
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    old = tuple(model.model_validate_json(fixture[key]) for model, key in zip(
        [EvaluationRequest, EvaluationResult, StandardDefinition], ["request_json", "result_json", "rule_snapshot_json"]))
    context.evaluations.save(*old)
    assert normalized(context.application.get_evaluation(old[1].evaluation_id)) == normalized(old)


def test_view_is_readonly_no_engine_no_current_metadata(lifecycle, monkeypatch):
    context, window, request, result, standard = lifecycle
    select_record(window, result.evaluation_id)
    before = raw_state(context, result.evaluation_id)
    coal_editor = window.evaluation_editor("gb-29446-2019")
    workspace = (window.last_result_id, coal_editor.gb29446_electricity.text())
    monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
    monkeypatch.setattr(context.application, "get_standard", forbidden)
    monkeypatch.setattr(context.application, "get_standard_for_evaluation", forbidden)
    window.view_selected_record()
    assert raw_state(context, result.evaluation_id) == before
    assert workspace == (window.last_result_id, coal_editor.gb29446_electricity.text())
    ordinary = detail_text(window)
    for expected in [
        "宁夏测试企业",
        "2026年6月",
        "炼焦煤",
        "重介",
        "560",
        "100",
        "折算系数 k = 1.12",
        "6.272",
        "2级",
        "第3.1条",
        "第5.2条",
        "附录A",
    ]:
        assert expected in ordinary
    # A4：记录视图里的 E_d / e_d 以真下标渲染；“Ed：560”是下标文本的纯文本投影。
    assert "Ed：560" in ordinary and "m：100" in ordinary
    content = window.record_detail_page.input_content
    assert content is not None and "vertical-align:sub" in content.toHtml()
    assert result.evaluation_id not in ordinary
    assert "numeric_profile_id" not in ordinary
    # B1：「技术详情」按钮已从普通界面移除，但底层 trace / rule snapshot / 审计数据必须原样保留。
    assert "技术详情" not in [
        button.text() for button in window.record_detail_page.findChildren(QPushButton)
    ]
    assert window.record_detail_page.findChild(QTextEdit, "record_detail_technical") is None
    trace = record_trace(window, result.evaluation_id)
    assert trace["evaluation_id"] == result.evaluation_id
    assert trace["rule_revision"] == 2
    assert trace["rule_snapshot_sha256"] == result.rule_snapshot_sha256
    assert trace["numeric_profile_id"] == result.numeric_profile_id
    assert trace["request_json"] == request.model_dump_json()
    assert trace["result_json"] == result.model_dump_json()
    assert trace["snapshot_json"] == standard.model_dump_json()
    assert trace["audit_count"] >= 1, "审计能力不得因移除按钮而消失"


def test_legacy_record_without_numeric_metadata_keeps_saved_conclusion(lifecycle, monkeypatch):
    context, window, request, result, standard = lifecycle
    legacy = result.model_copy(deep=True, update={
        "evaluation_id": "legacy-record", "numeric_profile_id": None,
        "numeric_contract_version": None, "calculator_version": None,
        "numeric_behavior_version": None,
    })
    legacy.results[0].actual_value = Decimal("5.0000004")
    legacy.results[0].grade = Grade.LEVEL_1
    context.evaluations.save(request, legacy, standard)
    select_record(window, legacy.evaluation_id)
    before = raw_state(context, legacy.evaluation_id)
    monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
    window.view_selected_record()
    ordinary = detail_text(window)
    # A5：旧 Profile 的记录只展示当时保存的结论，不替它补写当前比较语义。
    assert "判定：1级" in ordinary
    assert "历史记录的数值规则以原保存结果为准；本报告不重新判级。" in ordinary
    assert "原结果未重新计算" in ordinary
    assert "5.0000004" in ordinary
    assert "5.0000004 ≤ 5" not in ordinary
    assert "判级使用完整计算值" not in ordinary
    assert raw_state(context, legacy.evaluation_id) == before


def test_rule_drift_preserves_all_original_json_and_display(lifecycle, monkeypatch):
    context, window, request, result, standard = lifecycle
    original = normalized((request, result, standard))
    row_before = raw_state(context, result.evaluation_id)[0]
    install_r3(context, standard)
    select_record(window, result.evaluation_id)
    before = raw_state(context, result.evaluation_id)
    monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
    window.view_selected_record()
    assert raw_state(context, result.evaluation_id) == before
    assert raw_state(context, result.evaluation_id)[0] == row_before
    assert normalized(context.application.get_evaluation(result.evaluation_id)) == original
    assert "测试新版" not in detail_text(window)
    assert "仅供测试的新版依据" not in detail_text(window)
    # A5：原记录按保存下来的等级与依据展示（阈值不再出现在普通说明里，r3 的 6.5 也没有渗入）。
    assert "判定：2级（等级依据：第3.1条" in detail_text(window)
    assert "6.272" in detail_text(window)
    # B1：「技术详情」按钮已移除；原 Rule Snapshot 仍原样保存在记录里。
    trace = record_trace(window, result.evaluation_id)
    assert trace["rule_revision"] == 2
    assert trace["snapshot_json"] == standard.model_dump_json()
    summary = context.application.list_recent_evaluations()[0]
    assert summary.standard_title == standard.title
    assert summary.product_name == result.product_name


def test_history_source_uses_snapshot_hash_never_current(lifecycle, monkeypatch):
    """历史记录原文只按**快照** hash 解析，绝不退回当前标准（应用层不变量）。

    RS05 §四 之后普通界面不再打开本机 PDF，但该不变量本身没有消失：应用层来源服务
    （``find_evaluation_standard_source``）仍然只按原评价快照的
    ``source_file`` + ``source_sha256`` 定位原文。因此本用例把这半部分断言移到应用层
    端口上，并另外断言界面侧打开的是已登记的官方来源页面，既不是快照文件、也不是
    当前标准的文件。
    """
    context, window, request, result, standard = lifecycle
    # 小测试原文与真实测试 hash，不伪造正式 PDF。
    r2 = standard.model_copy(deep=True)
    old_pdf = context.paths.standards / "r2.pdf"
    old_pdf.write_bytes(b"test r2 PDF")
    r2.source_file = old_pdf.name
    r2.source_sha256 = hashlib.sha256(old_pdf.read_bytes()).hexdigest()
    for product in r2.products:
        for indicator in product.indicators:
            for reference in indicator.source_references:
                reference.source_file = r2.source_file
                reference.source_sha256 = r2.source_sha256
    context.standards.install(r2)
    record = context.application.evaluate(request)
    install_r3(context, r2)
    new_pdf = context.paths.standards / "r3.pdf"
    assert new_pdf.exists() and new_pdf.resolve() != old_pdf.resolve()

    # 「当前标准」这一侧确实有另一份可用的本机原文：r3.pdf 存在且 hash 吻合。
    current_standard = context.application.get_standard_for_evaluation(r2.id, date.today())
    assert current_standard is not None and current_standard.source_file == new_pdf.name
    assert context.application.find_standard_source(r2.id, evaluation_date=date.today()) == new_pdf.resolve()

    before = raw_state(context, record.evaluation_id)
    # 历史只读路径不得查询当前标准：一旦退回当前定义，下面两次调用会直接失败。
    monkeypatch.setattr(context.application, "get_standard", forbidden)
    monkeypatch.setattr(context.application, "get_standard_for_evaluation", forbidden)
    monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
    opened, warnings, informations, criticals = [], [], [], []
    monkeypatch.setattr("uebench.ui.main_window.QDesktopServices.openUrl", lambda url: opened.append(url) or True)
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, message: warnings.append(message))
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, message: informations.append(message))
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, _t, message: criticals.append(message))

    # 快照里存的是 r2 的 source_file/hash，与当前定义（r3.pdf）不同。
    _saved_request, _saved_result, snapshot = context.application.get_evaluation(record.evaluation_id)
    assert snapshot.source_file == old_pdf.name
    assert snapshot.source_sha256 == r2.source_sha256
    assert context.application.find_evaluation_standard_source(record.evaluation_id) == old_pdf.resolve()

    # 负向：快照原文消失后必须如实返回 None，绝不退回当前标准的 r3.pdf。
    old_pdf.unlink()
    assert not old_pdf.exists() and new_pdf.exists()
    assert context.application.find_evaluation_standard_source(record.evaluation_id) is None
    assert context.application.find_evaluation_standard_source("missing") is None

    # 界面侧（新契约）：历史记录的「查看标准原文」只打开已登记的官方来源页面，
    # 既不打开快照 PDF，也不打开当前标准的 PDF。
    official = official_source_url(record.standard_id)
    assert official is not None and QUrl(official).host() == "std.samr.gov.cn"
    window.open_evaluation_standard_source(record.evaluation_id)
    assert [url.toString() for url in opened] == [official]
    for url in opened:
        assert url.scheme() == "https"
        assert url.isLocalFile() is False
        assert "file://" not in url.toString().lower()
        assert ".pdf" not in url.toString().lower()
    assert warnings == [] and informations == [] and criticals == []
    assert raw_state(context, record.evaluation_id) == before


def test_total_count_is_not_recent_ten_and_ids_are_hidden(lifecycle):
    context, window, request, result, standard = lifecycle
    for _ in range(11):
        context.application.evaluate(request)
    window.refresh_all()
    assert context.application.count_evaluations() == 12
    assert window.home_recent.rowCount() == 6
    assert window.home_recent.columnCount() == 6
    # ECQ-RS05 M3：「评价记录」页首次进入时才加载。这里显式进入，使下面的记录表
    # 循环保持非空（否则该循环会静默变成空转）。
    window.home_all_records.click()
    assert window.pages.currentWidget() is window.page_widgets["records"]
    assert "共 12 条" in window.record_count_label.text()
    assert window.record_table.rowCount() == 12
    assert window.record_table.columnCount() == 7
    for table in [window.home_recent, window.record_table]:
        for row in range(table.rowCount()):
            hidden_id = table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            assert context.application.get_evaluation(hidden_id) is not None
            visible = " ".join(table.item(row, col).text() for col in range(table.columnCount()))
            assert hidden_id not in visible
            assert request.product_id not in visible
    select_record(window, result.evaluation_id)
    assert window._selected_record_id() == result.evaluation_id
    window.record_table.setCurrentCell(0, 4)
    assert window._selected_record_id() == window.record_table.item(0, 0).data(Qt.ItemDataRole.UserRole)


def test_selected_export_and_delete_keep_correct_hidden_id(lifecycle, monkeypatch, tmp_path):
    context, window, request, result, standard = lifecycle
    other = context.application.evaluate(request)
    select_record(window, result.evaluation_id)
    path = tmp_path / "原记录报告.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    window.export_selected_record()
    assert path.exists()
    event = next(event for event in context.audit.list_recent() if event.action == "WORKBOOK_EXPORT")
    assert event.entity_id == result.evaluation_id
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.delete_selected_record()
    assert context.application.get_evaluation(result.evaluation_id) is None
    assert context.application.get_evaluation(other.evaluation_id) is not None
    assert context.application.count_evaluations() == 1
    assert [s.evaluation_id for s in context.application.list_recent_evaluations()] == [other.evaluation_id]
    with context.database.engine.connect() as connection:
        assert connection.execute(text("SELECT deleted_at FROM evaluations WHERE evaluation_id=:id"), {"id": result.evaluation_id}).scalar_one() is not None
    assert any(e.action == "EVALUATION_DELETE" and e.entity_id == result.evaluation_id for e in context.audit.list_recent())


def test_future_preview_has_no_record_or_create_audit(lifecycle, monkeypatch):
    context, window, request, result, standard = lifecycle
    from uebench.application import product_scope

    future = standard.model_copy(deep=True, update={
        "id": "gb-29446-2099", "number": "GB 29446-2099", "version": "2099",
        "effective_date": date(2099, 1, 1),
    })
    monkeypatch.setattr(product_scope, "CATALOGUE_IDS", product_scope.CATALOGUE_IDS | {future.id})
    context.standards.install(future)
    preview = request.model_copy(update={"standard_id": future.id, "selection_mode": StandardSelectionMode.FUTURE})
    before = context.application.count_evaluations()
    creates = [e for e in context.audit.list_recent() if e.action == "EVALUATION_CREATE"]
    window.calculate_evaluation(preview)
    assert window.last_result_id is None
    assert context.application.count_evaluations() == before
    assert [e for e in context.audit.list_recent() if e.action == "EVALUATION_CREATE"] == creates


# B. GB29446 Product Lifecycle

@pytest.mark.parametrize("field", ["electricity_consumption", "raw_coal_input"])
@pytest.mark.parametrize("value", [None, "0", "-1"])
def test_incomplete_characterization_is_saved_and_explicit(lifecycle, field, value):
    context, window, request, result, standard = lifecycle
    request = request.model_copy(deep=True)
    if value is None:
        request.inputs.pop(field)
    else:
        request.inputs[field] = InputValue(value=value, unit=request.inputs[field].unit)
    saved = context.application.evaluate(request)
    assert saved.results[0].grade is Grade.INCOMPLETE
    select_record(window, saved.evaluation_id)
    window.view_selected_record()
    assert "等级：不完整" in detail_text(window)
    assert "未形成正常等级或符合性结论" in detail_text(window)
    assert "等级：1级" not in detail_text(window)
    assert context.application.count_evaluations() == 2


@pytest.mark.parametrize("value", ["abc", "NaN", "Infinity"])
def test_ingress_valueerror_never_saves(lifecycle, value):
    context, window, request, result, standard = lifecycle
    request = request.model_copy(deep=True)
    request.inputs["electricity_consumption"] = InputValue(value=value, unit="kW·h")
    before = raw_state(context, result.evaluation_id)
    with pytest.raises(ValueError):
        context.application.evaluate(request)
    assert context.application.count_evaluations() == 1
    assert raw_state(context, result.evaluation_id) == before


@pytest.mark.parametrize("drift", [False, True])
def test_based_on_record_fills_only_then_creates_new_record(lifecycle, monkeypatch, drift):
    context, window, request, result, standard = lifecycle
    original = raw_state(context, result.evaluation_id)[0]
    if drift:
        install_r3(context, standard)
    select_record(window, result.evaluation_id)
    notices = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, title, message: notices.append((title, message)))
    before = context.application.count_evaluations()
    with monkeypatch.context() as guard:
        guard.setattr(EvaluationEngine, "evaluate", forbidden)
        window.recalculate_selected_record()
    assert context.application.count_evaluations() == before
    assert window.last_result_id is None
    assert window.navigation.currentRow() == 2
    coal_editor = window.evaluation_editor("gb-29446-2019")
    assert coal_editor.gb29446_organization.text() == "宁夏测试企业"
    assert coal_editor.gb29446_custom_period.text() == "2026年6月"
    assert coal_editor.gb29446_notes.text() == "生命周期测试"
    assert coal_editor.gb29446_electricity.text() == "560"
    assert coal_editor.gb29446_raw_coal.text() == "100"
    assert coal_editor.gb29446_coal_type.currentData() == request.product_id
    assert coal_editor.gb29446_process.currentData() == "重介"
    assert coal_editor.gb29446_result_message.text() == "电量与原煤量已录入，等待计算。"
    if drift:
        assert len(notices) == 1
        assert all(part in notices[0][1] for part in ["规则修订 2", "规则修订 3", "原记录不会被修改"])
    else:
        assert notices == []
    assert coal_editor.gb29446_year.text() == ""
    coal_editor.gb29446_year.setText("2026")
    coal_editor.gb29446_electricity.setText("600")
    window.calculate_evaluation()
    assert window.last_result_id != result.evaluation_id
    saved_b = context.application.get_evaluation(window.last_result_id)
    assert saved_b[1].rule_revision == (3 if drift else 2)
    assert context.application.count_evaluations() == before + 1
    assert raw_state(context, result.evaluation_id)[0] == original
    assert coal_editor.gb29446_result_message.text() == "已生成对标记录。"
    assert len(notices) == int(drift)


def test_shared_based_on_record_entry_keeps_generic_standard(lifecycle, monkeypatch, synthetic_catalogue):
    """通用（非 GB29446）标准的「基于此记录重新评价」入口。

    RS05 §三 之后「基于此记录重新评价」属于正式评价入口：未纳入正式评价范围的通用
    夹具标准不能被它绕过，必须给出**确切的**范围拒绝理由，且不产生新记录、不改动页面
    状态。把该标准**有意**放进正式评价范围后（monkeypatch 的正是注册表本身，界面因此
    仍完全由注册表驱动），继续覆盖原用例的不变量：通用标准能经此入口正确回填表单。

    记录本身是**存量数据**：旧版本会为范围外标准写下正式记录，新版本必须保留它可查看但不
    允许借它重新进入正式评价，因此这里直接把记录写进仓储（见 ``seed_legacy_record``）。
    """
    context, window, _request_old, _result, _standard = lifecycle
    standard = make_standard()
    context.standards.install(standard)
    request = EvaluationRequest(evaluation_date=date.today(), standard_id=standard.id, product_id="product", input_mode="DIRECT", inputs={"actual": InputValue(value="15", unit="kgce/t")})
    assert evaluation_support.supports_formal_evaluation(standard.id) is False
    result = seed_legacy_record(context, request)
    select_record(window, result.evaluation_id)
    before = raw_state(context, result.evaluation_id)
    count_before = context.application.count_evaluations()
    form_before = (window.eval_product.currentData(), window.navigation.currentRow())
    monkeypatch.setattr(EvaluationEngine, "evaluate", forbidden)
    refusals, notices = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: refusals.append((title, message)))
    monkeypatch.setattr(QMessageBox, "information", lambda _parent, title, message: notices.append((title, message)))

    # 正式评价范围是应用层的固定注册表，与“标准库里有没有”无关。
    assert evaluation_support.supports_formal_evaluation(standard.id) is False
    window.recalculate_selected_record()

    # 确切的范围拒绝，而不是“随便返回了个假值”。
    expected_refusal = (
        FORMAL_EVALUATION_UNSUPPORTED_LABEL,
        f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，不能重新发起正式评价；原记录仍可查看。",
    )
    assert refusals == [expected_refusal]
    assert notices == []
    assert window.last_result_id is None
    assert window.eval_product.currentData() != "product"
    assert (window.eval_product.currentData(), window.navigation.currentRow()) == form_before
    assert raw_state(context, result.evaluation_id) == before
    assert context.application.count_evaluations() == count_before
    assert context.application.get_evaluation(result.evaluation_id) is not None

    # 有意放入正式评价范围：只改注册表，界面行为依旧全部来自注册表。
    extended = set(evaluation_support.SUPPORTED_EVALUATION_STANDARD_IDS) | {standard.id}
    monkeypatch.setattr(evaluation_support, "SUPPORTED_EVALUATION_STANDARD_IDS", frozenset(extended))
    assert evaluation_support.supports_formal_evaluation(standard.id) is True

    window.recalculate_selected_record()
    assert refusals == [expected_refusal], "范围内标准不得再触发范围拒绝"
    assert notices == []
    assert window.eval_product.currentData() == "product"
    assert window.eval_inputs.item(0, 2).text() == "15"
    assert raw_state(context, result.evaluation_id) == before
    # 只是回填表单以便重新发起正式评价，还没有生成任何新记录。
    assert window.last_result_id is None
    assert context.application.count_evaluations() == count_before


def test_backup_restore_preserves_old_r2_after_r3(lifecycle, tmp_path):
    context, window, request, result, standard = lifecycle
    before = normalized(context.application.get_evaluation(result.evaluation_id))
    install_r3(context, standard)
    archive = context.application.create_backup(tmp_path / "snapshot.uebackup")
    context.application.delete_evaluation(result.evaluation_id)
    context.application.restore_backup(archive)
    assert normalized(context.application.get_evaluation(result.evaluation_id)) == before


def test_two_real_processes_restore_ui_then_create_b_without_drifting_a(tmp_path):
    env = os.environ.copy()
    env.update(UEBENCH_DATA_DIR=str(tmp_path / "跨进程中文数据"), PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT), QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    common = (
        "from tests.test_gb29446_record_lifecycle import *\n"
        "from uebench.bootstrap import create_context\n"
        "context=create_context(enforce_standard_library_readiness=False)\n"
    )
    process_a = common + '''
standard=standard_r2()
context.standards.install(standard)
request=request_r2(standard)
result=context.application.evaluate(request)
assert result.results[0].grade is Grade.LEVEL_2
payload={"id":result.evaluation_id,"models":normalized((request,result,standard)),"pid":os.getpid()}
context.database.dispose()
print("RS02:"+json.dumps(payload,ensure_ascii=False))
'''
    def launch(code):
        completed = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        return json.loads(next(line[5:] for line in completed.stdout.splitlines() if line.startswith("RS02:")))
    a = launch(process_a)
    env["RS02_RECORD_A"] = json.dumps(a, ensure_ascii=False)
    process_b = common + '''
a=json.loads(os.environ["RS02_RECORD_A"])
assert os.getpid()!=a["pid"]
assert any(s.evaluation_id==a["id"] for s in context.application.list_recent_evaluations())
loaded=context.application.get_evaluation(a["id"])
assert normalized(loaded)==a["models"]
app=QApplication.instance() or QApplication([])
window=MainWindow(context.desktop)
window.show()
window.navigate("records")
select_record(window,a["id"])
before=raw_state(context,a["id"])
original_engine=EvaluationEngine.evaluate
EvaluationEngine.evaluate=forbidden
window.view_selected_record()
app.processEvents()
assert all(s in detail_text(window) for s in ["宁夏测试企业","2026年6月","炼焦煤","重介","560","100","1.12","6.272","2级","第5.2条","第3.1条"])
assert raw_state(context,a["id"])==before
window.navigate("records")
install_r3(context,loaded[2])
select_record(window,a["id"])
before=raw_state(context,a["id"])
window.view_selected_record()
trace=record_trace(window,a["id"])
assert trace["rule_revision"]==2 and trace["snapshot_json"]==loaded[2].model_dump_json()
assert "技术详情" not in [b.text() for b in window.record_detail_page.findChildren(QPushButton)]
assert "测试新版" not in detail_text(window)
assert raw_state(context,a["id"])==before
window.navigate("records")
notices=[]
QMessageBox.information=lambda _p,_t,m:notices.append(m)
window.recalculate_selected_record()
assert window.last_result_id is None
assert context.application.count_evaluations()==1
assert any("规则修订 2" in m and "规则修订 3" in m for m in notices)
assert normalized(context.application.get_evaluation(a["id"]))==a["models"]
EvaluationEngine.evaluate=original_engine
window.evaluation_editor("gb-29446-2019").gb29446_year.setText("2026")
window.evaluation_editor("gb-29446-2019").gb29446_electricity.setText("600")
window.calculate_evaluation()
assert window.last_result_id!=a["id"]
assert context.application.count_evaluations()==2
assert raw_state(context,a["id"])[0]==before[0]
assert normalized(context.application.get_evaluation(a["id"]))==a["models"]
assert context.application.get_evaluation(window.last_result_id)[1].rule_revision==3
window.close()
context.database.dispose()
print("RS02:"+json.dumps({"pid":os.getpid(),"restored":a["models"],"b":window.last_result_id}))
'''
    b = launch(process_b)
    assert b["pid"] != a["pid"]
    assert b["restored"] == a["models"]
    assert b["b"] != a["id"]
