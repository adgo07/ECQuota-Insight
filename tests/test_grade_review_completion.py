"""桌面续填、恢复和导出，使用独立临时业务目录。"""
import json
from zipfile import ZipFile

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from uebench.bootstrap import create_context
from uebench.ui.form_drafts import capture, populate
from uebench.ui.standard_ui import evaluation_editors
from uebench.ui.main_window import MainWindow
from uebench.application.backup_errors import BackupValidationError
from .test_management_records import snapshot
from .test_ui_phase1 import installed_context, window, fill_and_calculate


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_cement_incomplete_draft_preserves_shared_participants_and_fuel(app):
    sid = "gb-16780-2021"
    editor = evaluation_editors()[sid]
    form = editor.form
    form.organization.setText("多线")
    form.add_line()
    form.lines[0].name.setText("一号")
    form.lines[1].fuels.add()
    form.lines[1].fuels.table.item(0, 1).setText("12.")
    form.add_shared()
    form.shared[0].participants.item(0).setCheckState(Qt.CheckState.Checked)
    form.shared[0].amount.setText("0.00200")
    state = json.loads(json.dumps(capture(editor, sid)))
    other = evaluation_editors()[sid]
    populate(other, sid, state)
    assert other.form.shared[0].participants.item(0).checkState() == Qt.CheckState.Checked
    assert other.form.lines[1].fuels.table.item(0, 1).text() == "12."


def test_coke_incomplete_draft_preserves_dependent_options(app):
    sid = "gb-21342-2025"
    editor = evaluation_editors()[sid]
    form = editor.form
    form.energy_mode.setCurrentIndex(form.energy_mode.findData("flows"))
    flow = form.flows_form
    flow.add()
    combo = flow.table.cellWidget(0, 1)
    combo.setCurrentIndex(combo.findData("natural_gas"))
    method = flow.table.cellWidget(0, 9)
    method.setCurrentIndex(method.findData("heat"))
    flow.table.item(0, 2).setText("100.000")
    next(iter(flow.zeros.values())).setChecked(True)
    other = evaluation_editors()[sid]
    populate(other, sid, json.loads(json.dumps(capture(editor, sid))))
    assert other.form.flows_form.table.item(0, 2).text() == "100.000"


def test_restore_draft_after_restart_and_retire_only_on_success(window, monkeypatch):
    window.start_formal_evaluation()
    editor = window.evaluation_editor()
    editor.gb29446_electricity.setText("12.")
    assert not window.close()
    window._discard_prompt.button(QMessageBox.StandardButton.Save).click()
    assert not window.isVisible()
    assert len(list(window.drafts.folder.glob("*.json"))) == 1
    other = MainWindow(window.context)
    other.start_formal_evaluation()
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (args[3][0], True))
    other.draft_button.click()
    assert other.evaluation_editor().gb29446_electricity.text() == "12."
    assert other.context.application.count_evaluations() == 0
    fill_and_calculate(other)
    assert not list(other.drafts.folder.glob("*.json"))
    other.close()


def test_independent_drafts_with_same_enterprise_and_year(window, monkeypatch):
    window.start_formal_evaluation()
    editor = window.evaluation_editor()
    editor.gb29446_electricity.setText("111")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (args[3][-1], True))
    window.draft_button.click()
    assert not editor.gb29446_electricity.text()
    editor.gb29446_organization.setText("合成选煤企业")
    editor.gb29446_electricity.setText("222")
    assert window.drafts.flush()
    files = list(window.drafts.folder.glob("*.json"))
    assert {json.loads(path.read_bytes())["state"]["fields"]["electricity"] for path in files} == {"111", "222"}


def test_deleted_record_reinstates_original_snapshot(window):
    fill_and_calculate(window)
    service = window.context.application
    rid = window.last_result_id
    before = service.get_evaluation(rid)
    assert service.delete_evaluation(rid)
    assert [row.evaluation_id for row in service.deleted_evaluations()] == [rid]
    assert service.restore_evaluation(rid)
    assert service.get_evaluation(rid) == before
    assert not service.restore_evaluation(rid)
    assert not service.deleted_evaluations()


def test_migration_roundtrip(window, tmp_path, snapshot):
    fill_and_calculate(window)
    rid = window.last_result_id
    first = window.context
    first.trial_archive.archive(json.dumps(snapshot).encode())
    window.evaluation_editor().gb29446_electricity.setText("13.")
    assert window.drafts.flush()
    target = tmp_path / "迁移.uebackup"
    first.application.create_migration(target)
    with ZipFile(target) as archive:
        assert len(archive.namelist()) == 4
    second = create_context(tmp_path / "迁入")
    try:
        second.application.restore_backup(target)
        assert second.application.get_evaluation(rid) == first.application.get_evaluation(rid)
        assert len(second.trial_archive.load()[0]) == 1
        assert len(list((second.paths.root / "drafts").glob("*.json"))) == 1
        damaged = tmp_path / "损坏.uebackup"
        with ZipFile(target) as source, ZipFile(damaged, "w") as broken:
            for name in source.namelist():
                broken.writestr(name, b"{}" if name.startswith("drafts/") else source.read(name))
        with pytest.raises(BackupValidationError):
            second.application.restore_backup(damaged)
        assert second.application.get_evaluation(rid) == first.application.get_evaluation(rid)
    finally:
        second.database.dispose()
