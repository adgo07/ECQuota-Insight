"""按标准保存未校验的控件文本。草稿没有判级、快照或导出资格。"""
import json
from datetime import datetime
from uuid import uuid4

from PySide6.QtCore import Qt, QSaveFile, QIODevice, QTimer
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .coke_flows_form import COMPONENT, ENERGY, UNIT, METHOD, NODE, COEFFICIENT_UNIT, HEAT_UNIT, _TEXT_FIELDS


def _texts(fields):
    return {key: field.text() for key, field in fields.items()}


def _fill(fields, values):
    for key, widget in fields.items():
        widget.setText(values[key])


def _select(combo, value):
    if value is None:
        combo.setCurrentIndex(-1)
        return
    for i in range(combo.count()):
        if combo.itemText(i) == value:
            combo.setCurrentIndex(i)
            return
    raise ValueError("原选项已变化")


def _choice(combo):
    return combo.currentText() if combo.currentIndex() >= 0 else None


def _fuels(widget):
    table = widget.fuels.table
    return [[table.item(r, c).text() for c in range(3)] for r in range(table.rowCount())]


def _load_fuels(widget, rows):
    table = widget.fuels.table
    table.setRowCount(0)
    for r, row in enumerate(rows):
        widget.fuels.add()
        for c in range(3):
            table.item(r, c).setText(row[c])


def _coal_fields(editor):
    return {key: getattr(editor, "gb29446_" + key) for key in
            ("organization", "year", "custom_period", "electricity", "raw_coal", "notes")}


def _cement_fields(form):
    return {key: getattr(form, key) for key in ("organization", "year", "custom_period")}


# 先恢复能源、单位、方法，再恢复由这些选项决定的控件和文本。
_FLOW_CHOICES = (COMPONENT, ENERGY, UNIT, METHOD, NODE, COEFFICIENT_UNIT, HEAT_UNIT)


def capture(editor, sid):
    form = editor.form
    if sid == "gb-29446-2019":
        return dict(fields=_texts(_coal_fields(editor)), period=_choice(editor.gb29446_period),
                    coal=_choice(editor.gb29446_coal_type), process=_choice(editor.gb29446_process))
    if sid == "gb-21342-2025":
        flows = form.flows_form
        table = flows.table
        rows = []
        for r in range(table.rowCount()):
            rows.append(dict(choices={str(c): _choice(table.cellWidget(r, c)) for c in _FLOW_CHOICES
                                      if table.cellWidget(r, c) is not None},
                             cells={str(c): table.item(r, c).text() for c in _TEXT_FIELDS}))
        return dict(fields=_texts(form.fields), choices={k: _choice(v) for k, v in form.choices.items()},
                    zeros={k: v.isChecked() for k, v in flows.zeros.items()}, rows=rows)
    if sid != "gb-16780-2021":
        raise ValueError("当前表单不支持草稿")
    lines = [dict(name=line.name.text(), mode=_choice(line.mode), fields=_texts(line.fields),
                  fuels=_fuels(line), uid=line.line_id) for line in form.lines]
    shared = []
    for item in form.shared:
        members = item.participants
        ids = [members.item(n).data(Qt.ItemDataRole.UserRole) for n in range(members.count())
               if members.item(n).checkState() == Qt.CheckState.Checked]
        shared.append(dict(target=_choice(item.target), amount=item.amount.text(), fuels=_fuels(item), ids=ids))
    return dict(fields=_texts(_cement_fields(form)), period=_choice(form.period), lines=lines, shared=shared)


def populate(editor, sid, state):
    form = editor.form
    if sid == "gb-29446-2019":
        _select(editor.gb29446_period, state["period"])
        _select(editor.gb29446_coal_type, state["coal"])
        _select(editor.gb29446_process, state["process"])
        _fill(_coal_fields(editor), state["fields"])
    elif sid == "gb-21342-2025":
        for key, widget in form.choices.items():
            _select(widget, state["choices"][key])
        _fill(form.fields, state["fields"])
        flows = form.flows_form
        flows.table.setRowCount(0)
        for r, row in enumerate(state["rows"]):
            flows.add()
            for c in _FLOW_CHOICES:
                combo = flows.table.cellWidget(r, c)
                if combo is not None:
                    _select(combo, row["choices"][str(c)])
            for c in _TEXT_FIELDS:
                flows.table.item(r, c).setText(row["cells"][str(c)])
        for key, widget in flows.zeros.items():
            widget.setChecked(state["zeros"][key])
        flows._refresh_columns()
        form.update_conditions()
    else:
        _select(form.period, state["period"])
        _fill(_cement_fields(form), state["fields"])
        for widget in form.lines + form.shared:
            widget.setParent(None)
            widget.deleteLater()
        form.lines, form.shared = [], []
        for data in state["lines"]:
            line = form.add_line()
            line.line_id = data["uid"]
            line.name.setText(data["name"])
            _select(line.mode, data["mode"])
            _fill(line.fields, data["fields"])
            _load_fuels(line, data["fuels"])
        for data in state["shared"]:
            form.add_shared()
            item = form.shared[-1]
            _select(item.target, data["target"])
            item.amount.setText(data["amount"])
            item.refresh_lines(selected=set(data["ids"]))
            _load_fuels(item, data["fuels"])
    if capture(editor, sid) != state:
        raise ValueError("草稿字段不一致")


class FormDrafts:
    def __init__(self, window):
        self.window = window
        self.folder = window.context.data_directory / "drafts"
        self.active = {}
        self.pending = set()
        self.loading = False
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)

    def changed(self, editor):
        if not self.loading:
            self.pending.add(editor)
            self.timer.start(800)

    def flush(self):
        self.timer.stop()
        for editor in tuple(self.pending):
            try:
                sid = next(k for k, v in self.window.evaluation._evaluation_editors.items() if v is editor)
                state = capture(editor, sid)
                path = self.active.setdefault(editor, self.folder / (uuid4().hex + ".json"))
                data = json.dumps(dict(schema=1, standard=sid, state=state), ensure_ascii=False).encode()
                self.folder.mkdir(parents=True, exist_ok=True)
                file = QSaveFile(str(path))
                if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
                    raise OSError(file.errorString())
                self.pending.remove(editor)
            except (OSError, ValueError, TypeError, RuntimeError):
                self.window.draft_button.setText("草稿保存失败 · 重试")
                return False
        self.refresh()
        return True

    def refresh(self):
        try:
            count = sum(1 for path in self.folder.glob("*.json") if path.is_file())
            self.window.draft_button.setText(f"录入草稿（{count}）")
        except OSError:
            self.window.draft_button.setText("草稿目录不可读")

    def finish(self, editor):
        self.pending.discard(editor)
        path = self.active.pop(editor, None)
        if path:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                QMessageBox.warning(self.window, "草稿保留", "无法移除原草稿，请核对目录权限。")
            self.refresh()

    def choose(self):
        if not self.flush():
            return
        entries = {}
        skipped = 0
        for path in self.folder.glob("*.json"):
            try:
                doc = json.loads(path.read_bytes())
                sid, fields = doc["standard"], doc["state"]["fields"]
                if doc["schema"] != 1 or sid not in self.window.evaluation._evaluation_editors:
                    raise ValueError
                company = fields.get("organization") or fields.get("object_name") or "未填企业"
                when = datetime.fromtimestamp(path.stat().st_mtime)
                label = f"{when:%Y-%m-%d %H:%M:%S} · {sid.upper()} · {company} · {fields.get('year', '')} · {len(entries)+1}"
                entries[label] = (path, doc)
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                skipped += 1
        if skipped:
            QMessageBox.warning(self.window, "草稿读取", f"{skipped} 份草稿无法读取，原文件已保留。")
        fresh = "当前标准 · 新建空白表单"
        options = sorted(entries, reverse=True)
        if self.window.evaluation_editor() is not None:
            options.append(fresh)
        if not options:
            QMessageBox.information(self.window, "录入草稿", "暂无可用草稿。")
            return
        label, ok = QInputDialog.getItem(self.window, "继续录入", "选择草稿（当前未完成的录入已另存）",
                                         options, 0, False)
        if not ok:
            return
        if label == fresh:
            editor = self.window.evaluation_editor()
            sid = self.window.current_standard.id
            blank = type(editor)()
            blank.activate(self.window.current_standard)
            self.loading = True
            try:
                populate(editor, sid, capture(blank, sid))
            finally:
                self.loading = False
                blank.form.deleteLater()
                if blank.result_section is not None:
                    blank.result_section.deleteLater()
            self.active.pop(editor, None)
            self.window._unsaved_editors.discard(editor)
            self.window.evaluation.last_result_id = None
            editor.activate(self.window.current_standard)
            self.window.refresh_formal_evaluation_readiness()
            return
        path, doc = entries[label]
        sid = doc["standard"]
        index = self.window.eval_standard.findData(sid)
        if index < 0:
            QMessageBox.warning(self.window, "无法恢复草稿", "当前标准不可用，原草稿已保留。")
            return
        self.window.eval_standard.setCurrentIndex(index)
        editor = self.window.evaluation_editor()
        previous = capture(editor, sid)
        self.loading = True
        try:
            populate(editor, sid, doc["state"])
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, RuntimeError):
            populate(editor, sid, previous)
            QMessageBox.warning(self.window, "恢复失败", "草稿与当前表单不兼容，已保留原文件。")
            return
        finally:
            self.loading = False
        self.active[editor] = path
        self.window.evaluation._editor_inputs_changed(editor)
