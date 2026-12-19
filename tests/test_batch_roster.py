import os
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from uebench.application.batch_roster import BatchRoster, RosterImportError, resolve_standard
from uebench.bootstrap import create_context
from uebench.infrastructure.batch_workbook import read_roster_workbook


def standard(identifier, number, title, products):
    return SimpleNamespace(id=identifier, number=number, title=title,
                           products=[SimpleNamespace(name=x) for x in products])


COAL = standard("gb-29446-2019", "GB 29446-2019", "选煤电力消耗限额", ["炼焦煤选煤企业选煤电力单耗"])
CEMENT = standard("gb-16780-2021", "GB 16780-2021", "水泥单位产品能源消耗限额", ["水泥分线多指标评价"])
PIPE = standard("pipe", "GB 1-2000", "水泥管单位产品能源消耗限额", ["水泥管"])
STANDARDS = [COAL, CEMENT, PIPE]


@pytest.mark.parametrize(("period", "expected"), [
    ("一季度", "2025年一季度"),
    ("第2季度", "2025年第2季度"),
    ("上半年", "2025年上半年"),
    ("2025年第三季度", "2025年第三季度"),
    ("2025-01-01至2025-02-01", "2025-01-01至2025-02-01"),
])
def test_trial_period_adds_year_only_to_named_periods(period, expected):
    from uebench.ui.batch_entry import trial_period

    assert trial_period(SimpleNamespace(year="2025", period=period)) == expected


def test_roster_imports_prefaced_workbook_without_consumption_columns(tmp_path):
    source = tmp_path / "年度汇总.xlsx"
    workbook = Workbook()
    workbook.active.append(["填表说明"])
    sheet = workbook.create_sheet("耗能企业")
    for row in (
        ["2025年度企业报表"], [], [],
        ["企业名称", "主要产品", "所属行业", "统计期", "年度产量（t）", "单位产品能耗"],
        ["  西川公司", "炼焦煤", "煤炭洗选", "2025年全年", 1200000.25, "=100/20"],
        ["西川公司", "炼焦煤", "煤炭洗选", "2025年全年", 1, 2],
        ["西川公司", "水泥粉磨", "水泥", "2025年5月"],
        ["西川公司", "水泥粉磨", "水泥", "2025年8月"],
        ["", "水泥粉磨", "水泥", "2025年全年"],
        ["=企业引用", "水泥粉磨", "水泥", "2025年全年"],
    ):
        sheet.append(row)
    hidden = workbook.create_sheet("隐藏名单")
    hidden.sheet_state = "hidden"
    hidden.append(["企业名称"])
    hidden.append(["隐藏企业"])
    workbook.save(source)
    store = create_context(tmp_path / "data").create_batch_roster()
    result = store.import_file(source, STANDARDS)
    assert result.added == 3 and result.duplicates == ["耗能企业 第 6 行"]
    assert result.trimmed == ["耗能企业 第 5 行"]
    assert "第 9 行" in result.invalid[0] and "第 10 行" in result.invalid[1]
    assert result.ignored_sheets == ["Sheet"]
    assert [r.standard_id for r in store.rows] == [COAL.id, CEMENT.id, CEMENT.id]
    assert [r.period for r in store.rows] == ["全年", "5月", "8月"]
    assert store.year == "2025" and store.imported_at
    persisted = BatchRoster(store.path)
    assert persisted.rows == store.rows and "1200000" not in store.path.read_text("utf8")


def test_roster_import_csv_and_plain_paste_flags_bad_lines(tmp_path):
    store = BatchRoster(tmp_path / "batch.json")
    store.configure("焦化企业", "2025", "一季度")
    csv_file = tmp_path / "集团名单.csv"
    csv_file.write_bytes("企业名称,标准编号,统计年度,期间\n甲厂,GB 29446—2019,2025,2024年全年\n"
                         "甲厂,GB 29446—2019,2025,一季度\n乙厂,未知标准,2025,全年".encode("gb18030"))
    result = store.import_file(csv_file, STANDARDS)
    assert result.added == 2 and "不一致" in result.invalid[0]
    a, b = store.rows
    assert a.standard_id == COAL.id and b.standard_id == "" and b.standard_hint == "未知标准"
    info = store.import_text("丙厂\n\n 丙厂 \n", STANDARDS)
    assert info.added == 1 and info.invalid and info.duplicates and info.trimmed
    assert "重复 1 行" in info.summary() and "需修正 1 行" in info.summary()
    assert store.rows[-1].year == "2025" and store.rows[-1].period == "一季度"


def test_routes_require_unambiguous_match(tmp_path):
    other = standard("older", "GB 29446-2000", "选煤电力消耗限额", ["炼焦煤选煤企业选煤电力单耗"])
    assert not resolve_standard("", "炼焦煤", "煤炭洗选", [COAL, other])
    assert not resolve_standard("未知编号", "炼焦煤", "", STANDARDS)
    assert resolve_standard("GB29446—2019", "", "", STANDARDS) == COAL.id
    assert resolve_standard("", "熟料/水泥", "水泥", STANDARDS) == CEMENT.id


def test_binding_only_completes_its_task_and_detects_concurrent_changes(tmp_path):
    store = BatchRoster(tmp_path / "batch.json")
    store.import_text("企业名称\t标准\t期间\n甲厂\tGB 29446-2019\t2025年5月\n甲厂\tGB 29446-2019\t2025年6月", STANDARDS)
    first, second = store.rows
    stale = BatchRoster(store.path)
    store.start(first.id, COAL.id)
    store.complete(first.id, "正式记录", "formal-1", "2级")
    with pytest.raises(ValueError, match="其他窗口"):
        stale.clear()
    assert stale.get(first.id).record_key == "formal-1"
    assert stale.get(second.id).state == "未开始"
    stale.start(second.id, COAL.id)
    with pytest.raises(ValueError, match="已绑定"):
        stale.complete(second.id, "正式记录", "formal-1", "2级")
    stale.missing(second.id, "缺少原煤量")
    assert BatchRoster(store.path).get(second.id).reason == "缺少原煤量"
    stale.clear()
    assert BatchRoster(store.path).rows == []


def test_workbench_direct_start_and_focus_next(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from uebench.ui.batch_workbench import BatchWorkbench

    app = QApplication.instance() or QApplication([])
    store = BatchRoster(tmp_path / "batch.json")
    store.import_text("企业名称\t主要产品\t统计期\n甲\t炼焦煤\t2025年全年\n乙\t待确认\t2025年全年", STANDARDS)
    workbench = BatchWorkbench(store, STANDARDS)
    captured = []
    workbench.start_requested.connect(captured.append)
    first, second = store.rows
    workbench.table.cellWidget(0, 5).click()
    assert captured == [first.id]
    assert store.get(first.id).state == "进行中"
    store.complete(first.id, "正式记录", "abc", "2级")
    workbench.refresh(prefer_next_after=first.id)
    assert workbench.selected_id() == second.id
    assert "已完成 1/2" in workbench.progress.text() and "正式 1" in workbench.progress.text()
    opened = []
    workbench.result_requested.connect(opened.append)
    workbench.table.cellWidget(0, 5).click()
    assert opened == [first.id]
    assert second.organization in workbench.next_button.toolTip()
    assert workbench.next_button.text() == "打开所选任务"
    assert workbench.standard_filter.itemText(1) == "正式评价"
    assert workbench.standard_filter.itemText(3) == "待确认"
    workbench.standard_filter.setCurrentIndex(1)
    assert workbench.table.rowCount() == 1 and workbench.selected_id() == first.id
    workbench.status_tabs.setCurrentIndex(1)
    assert workbench.table.rowCount() == 0
    workbench.standard_filter.setCurrentIndex(3)
    assert workbench.table.rowCount() == 1 and workbench.selected_id() == second.id
    assert "正式评价" in workbench.modes[COAL.id]
    monkeypatch.setattr(workbench, "_choose_standard", lambda task: "")
    workbench.next_button.click()
    assert captured == [first.id] and store.get(second.id).state == "未开始"
    store.missing(second.id, "缺少产量")
    workbench.refresh()
    assert workbench.table.rowCount() == 0
    assert [workbench.status_tabs.tabText(i) for i in range(4)] == ["全部 1", "待办 0", "缺项 1", "已完成 0"]
    workbench.status_tabs.setCurrentIndex(2)
    assert workbench.table.rowCount() == 1 and workbench.table.item(0, 4).text() == "缺少产量"
    store.start(second.id, COAL.id)
    store.complete(second.id, "正式记录", "efg", "2级")
    workbench.refresh(prefer_next_after=second.id)
    assert workbench.table.rowCount() == 2
    export = []
    workbench.ledger_requested.connect(lambda: export.append(True))
    assert workbench.next_button.text() == "打开所选任务"
    assert workbench.ledger_button.text() == "核对结果并导出"
    workbench.ledger_button.click()
    assert export
    workbench.close()

def test_deleted_bound_record_remains_recoverable_or_can_be_reprocessed(tmp_path):
    from uebench.application.management_records import LedgerRow
    store = BatchRoster(tmp_path / "roster.json")
    store.import_text("2025年度煤业公司", STANDARDS)
    task_id = store.rows[0].id
    store.start(task_id, COAL.id)
    store.complete(task_id, "正式记录", "old", "2级")
    assert store.import_text("2025年度煤业公司", STANDARDS).added == 0
    store.reconcile_records([])
    assert store.get(task_id).state == "缺项"
    assert store.get(task_id).record_key == "old"
    valid = LedgerRow("正式记录", "2025年度煤业公司", "2025", "GB 29446", "2级", "", "old")
    store.reconcile_records([valid])
    assert store.get(task_id).state == "已完成"
    store.reconcile_records([])
    store.start(task_id, COAL.id)
    store.complete(task_id, "正式记录", "new", "1级")
    assert store.get(task_id).record_key == "new"


def test_wrong_table_and_failed_atomic_replace_preserve_previous_batch(tmp_path, monkeypatch):
    store = BatchRoster(tmp_path / "batch.json")
    store.import_text("原企业", STANDARDS)
    source = tmp_path / "数据.csv"
    source.write_text("序号,说明\n1,备注", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="企业名称"):
        store.import_file(source, STANDARDS)

    def disk_full(*_args):
        raise OSError("磁盘空间不足")

    monkeypatch.setattr(os, "replace", disk_full)
    with pytest.raises(OSError):
        store.import_text("新企业", STANDARDS)
    assert [r.organization for r in store.rows] == ["原企业"]
    assert BatchRoster(store.path).rows == store.rows


@pytest.mark.parametrize("corrupt_member", [None, "xl/workbook.xml", "xl/worksheets/sheet2.xml"])
def test_malformed_workbook_reports_import_error_and_preserves_batch(tmp_path, corrupt_member):
    store = BatchRoster(tmp_path / "batch.json", workbook_reader=read_roster_workbook)
    store.import_text("原企业", STANDARDS)
    original = store.path.read_bytes()
    source = tmp_path / "corrupt.xlsx"
    if corrupt_member is None:
        source.write_bytes(b"invalid XLSX")
    else:
        workbook = Workbook()
        workbook.active.append(["企业名称"])
        workbook.active.append(["正常新企业"])
        sheet = workbook.create_sheet("第二个名单")
        sheet.append(["企业名称"])
        sheet.append(["另一家企业"])
        intact = tmp_path / "intact.xlsx"
        workbook.save(intact)
        with ZipFile(intact) as clean, ZipFile(source, "w") as corrupt:
            for member in clean.namelist():
                data = clean.read(member)
                if member == corrupt_member:
                    data = data.rsplit(b"</", 1)[0]
                corrupt.writestr(member, data)

    with pytest.raises(RosterImportError, match="无法读取 Excel 名单"):
        store.import_file(source, STANDARDS)
    assert store.path.read_bytes() == original
    assert [row.organization for row in store.rows] == ["原企业"]
    source.rename(tmp_path / "released.xlsx")


def test_optional_source_inputs_are_lexical_bound_and_prefilled(tmp_path):
    from PySide6.QtWidgets import QApplication
    from uebench.application.batch_inputs import FORM_COLUMNS
    from uebench.ui.batch_entry import _prefill_form
    from uebench.ui.coal_desktop import CoalEditor
    from uebench.ui.cement_desktop import CementEditor
    from uebench.ui.coke_desktop import CokeEditor

    app = QApplication.instance() or QApplication([])
    coke = standard("gb-21342-2025", "GB 21342-2025", "焦炭", [])
    electricity, raw = FORM_COLUMNS[COAL.id]
    clinker, _, cement_output = FORM_COLUMNS[CEMENT.id]
    dry_coke = "干全焦产量（t）"
    book = Workbook()
    sheet = book.active
    sheet.append(["企业名称", "标准编号", electricity, raw, clinker, cement_output, dry_coke, "综合能耗（tce）"])
    sheet.append(["选煤甲", COAL.number, "6720000.000", "1200000", None, None, None, 555])
    sheet.append(["水泥乙", CEMENT.number, None, None, "521.00", "6.2e2", "5", None])
    sheet.append(["焦化丙", coke.number, None, None, None, None, "1000.25"])
    sheet.append(["选煤丁", COAL.number, 12.5, "=2+3"])
    sheet.append(["选煤戊", COAL.number, "#DIV/0!", "NaN"])
    source = tmp_path / "填报.xlsx"
    book.save(source)
    store = BatchRoster(tmp_path / "批次.json", workbook_reader=read_roster_workbook)
    feedback = store.import_file(source, [COAL, CEMENT, coke])
    assert feedback.added == 5 and not feedback.invalid
    assert len(feedback.accepted_inputs) == 5 and len(feedback.skipped_inputs) == 5
    assert feedback.ignored_columns == ["综合能耗（tce）"]
    store.reload()
    coal, cement, carbon = store.rows[:3]
    first = CoalEditor()
    _prefill_form(first, coal)
    assert first.gb29446_electricity.text() == "6720000.000"
    assert first.gb29446_raw_coal.text() == "1200000"
    second = CementEditor()
    _prefill_form(second, cement)
    assert second.form.lines[0].fields["clinker.production_t"].text() == "521.00"
    assert second.form.lines[0].fields["cement.production_t"].text() == "6.2e2"
    third = CokeEditor()
    _prefill_form(third, carbon)
    assert third.form.fields["dry_coke_output_t"].text() == "1000.25"
    assert all(not row.form_inputs for row in store.rows[3:])
    # 更换适用标准后，原企业列不能串入其他评价。
    _prefill_form(CokeEditor(), coal.model_copy(update={"standard_id": coke.id}))


def test_csv_decimal_rejection_preserves_identity_and_other_values(tmp_path):
    from uebench.application.batch_inputs import FORM_COLUMNS
    electricity, raw = FORM_COLUMNS[COAL.id]
    source = tmp_path / "批次.csv"
    source.write_text(f"企业名称,标准编号,{electricity},{raw}\n洗煤甲,{COAL.number},1_200,6720000.000\n"
                      f"洗煤乙,{COAL.number},0,=20\n", encoding="utf-8")
    store = BatchRoster(tmp_path / "批次.json")
    report = store.import_file(source, [COAL])
    assert report.added == 2 and len(report.skipped_inputs) == 3
    assert store.rows[0].form_inputs == {raw: "6720000.000"}
    assert store.rows[1].form_inputs == {}


def test_paste_keeps_identity_and_reports_skipped_business_values(tmp_path):
    from uebench.application.batch_inputs import FORM_COLUMNS, column_guide

    electricity, raw = FORM_COLUMNS[COAL.id]
    store = BatchRoster(tmp_path / "批次.json")
    report = store.import_text(f"企业名称\t标准编号\t统计年度\t{electricity}\t{raw}\n"
                               f"洗煤甲\t{COAL.number}\t2025\t6720000.000\t1200000", [COAL])
    assert report.added == 1 and not report.accepted_inputs
    assert len(report.skipped_inputs) == 2 and all("文件导入" in reason for reason in report.skipped_inputs)
    assert "2 格业务数值待核对" in report.summary()
    assert "可在办理时补录" in report.summary()
    assert store.rows[0].form_inputs == {}
    assert store.rows[0].year == "2025"
    guidance = column_guide()
    assert "所属行业" in guidance and "仅文件导入" in guidance
    assert all(header in guidance for columns in FORM_COLUMNS.values() for header in columns)
