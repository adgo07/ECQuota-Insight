"""建筑陶瓷和汽车用平板玻璃的分档产量录入。"""

from dataclasses import dataclass

from PySide6.QtWidgets import QCheckBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout

from uebench.domain.nx15.construction_products import share_condition_keys, share_groups

from .numeric_feedback import DecimalField


@dataclass(frozen=True)
class ShareInputs:
    use_percent: QCheckBox
    quantities: dict[str, dict[str, DecimalField]]


def build_share_inputs(standard_id, row_key, form, editors, existing):
    groups = share_groups(standard_id, row_key)
    if not groups:
        return None
    identity = tuple(groups)
    if identity in existing:
        return existing[identity]
    percent_editors = [editors[key] for key in share_condition_keys(standard_id, row_key)]
    use_percent = QCheckBox("使用已核定的分档占比")
    use_percent.setAccessibleDescription("选中后填写核定占比，取消选中后填写同期分档合格品产量。")
    form.addRow(use_percent)
    panel = QGroupBox("同期分档合格品产量")
    layout = QVBoxLayout(panel)
    quantities = {}
    for name, (unit, bands) in groups.items():
        group = QGroupBox(name)
        group_form = QFormLayout(group)
        group_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        amounts = {}
        for key, label, _ in bands:
            title = f"{label}（{unit}）"
            editor = DecimalField(f"{name} · {title}", domain="nonnegative")
            editor.setPlaceholderText("无产量可留空")
            caption = QLabel(title)
            caption.setBuddy(editor)
            group_form.addRow(caption, editor.feedback_widget)
            amounts[key] = editor
        quantities[name] = amounts
        layout.addWidget(group)
    form.addRow(panel)

    def show_mode(checked):
        panel.setVisible(not checked)
        for editor in percent_editors:
            form.setRowVisible(editor.feedback_widget, checked)

    use_percent.toggled.connect(show_mode)
    show_mode(False)
    result = ShareInputs(use_percent, quantities)
    existing[identity] = result
    return result


def share_uses_percent(components):
    return components is None or components.use_percent.isChecked()


def read_share_inputs(components, problems=None):
    if share_uses_percent(components):
        return None
    result = {}
    for name, editors in components.quantities.items():
        amounts = {}
        for key, editor in editors.items():
            if problems is not None and (message := editor.check_on_submit()):
                problems[editor] = message
            amounts[key] = editor.text().strip() or "0"
        result[name] = amounts
    return result
