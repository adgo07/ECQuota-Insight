from __future__ import annotations

import logging
from collections import Counter
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QObject, QSettings, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QComboBox, QMessageBox, QRadioButton

from uebench.application.evaluation_support import (
    FORMAL_EVALUATION_UNSUPPORTED_LABEL,
    filter_formally_evaluable,
    supports_formal_evaluation,
)
from uebench.application.facade import ApplicationFacade
from uebench.application.gb29446 import period_year, valid_period_year
from uebench.application.official_sources import (
    NO_OFFICIAL_SOURCE_LABEL,
    official_source_platform_name,
    official_source_url,
)
from uebench.domain.models import (
    EnergyLine,
    EvaluationRequest,
    DataType,
    GRADE_LABELS,
    Grade,
    InputMode,
    InputValue,
    SelectionLevel,
    StandardSelectionMode,
    ProductionLine,
    StandardDefinition,
)

from .evaluation_page import EvaluationPage
from .message_box import friendly_error
from .page_widgets import append_table_row, table_item
from .presentation import software_support_text
from .standard_editors import EvaluationEditor
from .standard_ui import evaluation_editors, standard_adapter


NO_FORMAL_STANDARD_MESSAGE = "本机标准库中没有已纳入正式评价范围的标准，请安装完整的新版本。"


_LOGGER = logging.getLogger(__name__)


class EvaluationController(QObject):
    """组织正式对标页面的标准选择、计算和已保存请求回填。"""

    editor_changed = Signal(object)
    editor_saved = Signal(object)
    readiness_changed = Signal()
    navigation_requested = Signal()
    source_requested = Signal(str)
    record_saved = Signal()
    record_requested = Signal(str)
    export_requested = Signal(str)

    def __init__(self, application: ApplicationFacade, data_directory: Path, parent: QObject) -> None:
        super().__init__(parent)
        self.application = application
        self.current_standard: StandardDefinition | None = None
        self.last_result_id: str | None = None
        self._calculating = False
        self._evaluation_editors = evaluation_editors()
        self._evaluation_preferences = QSettings(str(data_directory / "preferences.ini"), QSettings.Format.IniFormat)
        self._unvisited_editors = set(self._evaluation_editors.values())
        previous_year = self._evaluation_preferences.value("evaluation/statistics_year", "", type=str)
        if valid_period_year(previous_year):
            for editor in self._evaluation_editors.values():
                with QSignalBlocker(editor.year_input):
                    editor.year_input.setText(previous_year)
        self.page = EvaluationPage(self._evaluation_editors)
        self._connect_page()
        self._sync_mode_buttons()

    def _connect_page(self) -> None:
        self.page.eval_standard_open.clicked.connect(self.open_selected_standard_source)
        self.page.eval_standard.currentIndexChanged.connect(self._standard_changed)
        self.page.eval_product.currentIndexChanged.connect(self._product_changed)
        self.page.eval_mode.currentIndexChanged.connect(self._refresh_input_table)
        self.page.direct_mode_button.clicked.connect(lambda: self._set_input_mode(InputMode.DIRECT))
        self.page.detail_mode_button.clicked.connect(lambda: self._set_input_mode(InputMode.DETAIL))
        self.page.calculate_button.clicked.connect(lambda: self.calculate_evaluation())
        self.page.recalculate_menu.addAction("重新计算并生成新记录", lambda: self.calculate_evaluation())
        for editor in self._evaluation_editors.values():
            editor.form.changed.connect(lambda linked=editor: self._editor_inputs_changed(linked))
            editor.view_record.clicked.connect(
                lambda _checked=False, linked=editor:
                self.record_requested.emit(linked.saved_id) if linked.saved_id else None
            )
            editor.export_word.clicked.connect(
                lambda _checked=False, linked=editor:
                self.export_requested.emit(linked.saved_id) if linked.saved_id else None
            )

    def on_enter(self) -> None:
        self._unvisited_editors.discard(self.evaluation_editor())

    def apply_readiness(self, message: str | None) -> None:
        self.page.evaluation_readiness_notice.setText(message or "")
        self.page.evaluation_readiness_notice.setVisible(message is not None)
        editor = self.evaluation_editor()
        editor_ready = editor is None or (
            editor.check_ready(self.current_standard) and (editor.saved_id is None or editor.repeat_after_save)
        )
        self.page.calculate_button.setEnabled(message is None and editor_ready and not self._calculating)
        self._sync_evaluation_actions()

    def prepare_recalculation(self, request: EvaluationRequest) -> bool:
        self.refresh_standard_combo()
        new_request = request.model_copy(update={"selection_mode": StandardSelectionMode.CURRENT})
        if not self._load_request_into_form(new_request):
            return False
        self.last_result_id = None
        self.page.eval_results.setRowCount(0)
        self.page.eval_summary.clear()
        editor = self.evaluation_editor()
        if editor is not None:
            editor.invalidate()
        return True

    def _selection_mode(self) -> StandardSelectionMode:
        """新建评价固定使用**当前正式可评价**标准（ECQ-RS05 M2 §四）。

        请求模型仍带 ``selection_mode`` 字段：既有存档、历史记录与领域层
        （``StandardSelectionMode`` 的 CURRENT / HISTORICAL / FUTURE 语义）都保持不变，
        只是普通界面不再提供“历史 / 尚未实施”入口——0.2.0 没有它们的用户用途。
        """

        return StandardSelectionMode.CURRENT

    def _standards_for_selection(self) -> list[StandardDefinition]:
        return self.application.list_standards_for_selection(date.today(), self._selection_mode())

    def _formally_evaluable_standards(self) -> list[StandardDefinition]:
        """当前选择方式下**可以正式评价**的标准（正式评价范围注册表决定）。"""

        standards = filter_formally_evaluable(self._standards_for_selection())
        def primary(standard):
            adapter = standard_adapter(standard.id)
            return bool(adapter and adapter.primary_evaluation)

        return sorted(standards, key=primary, reverse=True)

    def refresh_standard_combo(self) -> None:
        selected = self.page.eval_standard.currentData() if self.page.eval_standard.count() else None
        self.page.eval_standard.blockSignals(True)
        self.page.eval_standard.clear()
        # 库里“有”这个标准 ≠ 软件“正式支持评价”这个标准。下拉框只提供正式评价
        # 范围内的标准，其余标准仍留在标准库中作为目录/参考资料。
        evaluable = self._formally_evaluable_standards()
        for standard in evaluable:
            self.page.eval_standard.addItem(f"{standard.number} {standard.title}", standard.id)
        restored = False
        if selected:
            index = self.page.eval_standard.findData(selected)
            if index >= 0:
                self.page.eval_standard.setCurrentIndex(index)
                restored = True
        if not restored and self.page.eval_standard.count():
            self.page.eval_standard.setCurrentIndex(0)
        self.page.eval_standard.blockSignals(False)
        count = self.page.eval_standard.count()
        direct_selection = 2 <= count <= 5
        for button in self.page.eval_standard_choice_group.buttons():
            self.page.eval_standard_choice_group.removeButton(button)
            self.page.eval_standard_choices_layout.removeWidget(button)
            button.hide()
            button.deleteLater()
        if direct_selection:
            for index in range(count):
                radio = QRadioButton(self.page.eval_standard.itemText(index))
                self.page.eval_standard_choice_group.addButton(radio, index)
                self.page.eval_standard_choices_layout.addWidget(radio)
        self.page.eval_standard_choices.setVisible(direct_selection)
        self.page.eval_standard.setVisible(count > 5)
        self.page.eval_standard.setEnabled(count > 5)
        self.page.eval_standard_summary.setVisible(count <= 1)
        names = "、".join(f"{item.number} {item.title}" for item in evaluable)
        self.page.eval_standard.setToolTip(f"本版本正式评价范围：{names}。" if names else NO_FORMAL_STANDARD_MESSAGE)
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
        while self.page.selection_form.count():
            item = self.page.selection_form.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.page.selection_widgets = []

    def _product_selection_value(self, product, level: SelectionLevel) -> str:
        value = product.selection_values.get(level.key)
        if value is not None and str(value).strip():
            return str(value).strip()
        # Fallback for legacy rules without selection metadata.
        return product.name

    def _selection_raw_value(self, level_index: int) -> str | None:
        if level_index < 0 or level_index >= len(self.page.selection_widgets):
            return None
        _level, combo = self.page.selection_widgets[level_index]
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
            return self._product_selection_value(product, self.page.selection_widgets[level_index][0]) if product else None
        if text.startswith("__value__:"):
            return text.split(":", 1)[1]
        return text

    def _products_matching_selection(self, before_level: int | None = None) -> list:
        if self.current_standard is None:
            return []
        products = list(self.current_standard.products)
        limit = len(self.page.selection_widgets) if before_level is None else before_level
        for index in range(limit):
            selected = self._selection_raw_value(index)
            if selected is None:
                continue
            level = self.page.selection_widgets[index][0]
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
        for index in range(start_index, len(self.page.selection_widgets)):
            level, combo = self.page.selection_widgets[index]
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
            self.page.eval_product.setCurrentIndex(-1)
            return
        product_id: str | None = None
        if self.page.selection_widgets:
            last_data = self.page.selection_widgets[-1][1].currentData()
            if isinstance(last_data, str) and last_data.startswith("__product__:"):
                product_id = last_data.split(":", 1)[1]
            else:
                products = self._products_matching_selection()
                if len(products) == 1:
                    product_id = products[0].id
        index = self.page.eval_product.findData(product_id) if product_id else -1
        self.page.eval_product.blockSignals(True)
        self.page.eval_product.setCurrentIndex(index)
        self.page.eval_product.blockSignals(False)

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
            self.page.selection_form.addRow(level.label, combo)
            self.page.selection_widgets.append((level, combo))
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
        self.editor_changed.emit(editor)
        self._sync_editor_product(editor.invalidate())
        if editor.refresh_readiness_on_input:
            self.readiness_changed.emit()
        else:
            self._sync_evaluation_actions()

    def _sync_editor_product(self, product_id):
        if product_id is not None:
            index = self.page.eval_product.findData(product_id)
            if index >= 0:
                self.page.eval_product.blockSignals(True)
                self.page.eval_product.setCurrentIndex(index)
                self.page.eval_product.blockSignals(False)

    def _set_evaluation_view(self) -> None:
        active_editor = self.evaluation_editor()
        for editor in self._evaluation_editors.values():
            editor.show(editor is active_editor)
        show_generic = active_editor is None
        self.page.generic_form_container.setVisible(show_generic)
        self.page.input_controls_container.setVisible(show_generic)
        self.page.generic_result_section.setVisible(show_generic)

    def _refresh_official_source_controls(self) -> None:
        """「查看标准原文」只使用已登记的官方来源；未登记时禁用并如实说明。"""

        standard_id = self.page.eval_standard.currentData()
        url = official_source_url(standard_id) if standard_id else None
        platform = official_source_platform_name(url) if url else NO_OFFICIAL_SOURCE_LABEL
        self.page.eval_standard_open.setEnabled(url is not None)
        self.page.eval_standard_open.setToolTip(platform)
        self.page.eval_official_status.setText(platform)
        self.page.eval_support_label.setText(software_support_text(standard_id) if standard_id else "—")

    def _standard_changed(self) -> None:
        standard_id = self.page.eval_standard.currentData()
        radio = self.page.eval_standard_choice_group.button(self.page.eval_standard.currentIndex())
        if radio is not None:
            radio.setChecked(True)
        mode = self._selection_mode()
        self.current_standard = (
            self.application.get_standard_for_evaluation(standard_id, date.today(), mode)
            if standard_id else None
        )
        self.page.eval_standard_summary.setText(
            f"{self.current_standard.number}　{self.current_standard.title}" if self.current_standard else ""
        )
        self.page.eval_product.blockSignals(True)
        self.page.eval_product.clear()
        if self.current_standard:
            product_name_counts = Counter(product.name for product in self.current_standard.products)
            for product in self.current_standard.products:
                display_name = self._display_product_name(product, product_name_counts)
                self.page.eval_product.addItem(display_name, product.id)
            self.page.eval_date.setDate(QDate.currentDate())
            warning = self.current_standard.selection_warning(date.today())
            # 新建评价只提供“当前正式可评价”的标准，因此正常情况下这里没有需要重复的
            # 说明；只有规则数据本身带出的警告（例如尚未实施）才显示。
            self.page.eval_standard_status.setText(warning or "")
        else:
            self.page.eval_standard_status.clear()
        self.page.eval_standard_status.setVisible(bool(self.page.eval_standard_status.text()))
        self.page.eval_product.blockSignals(False)
        self._refresh_official_source_controls()
        self._set_evaluation_view()
        editor = self.evaluation_editor()
        if editor is not None:
            self._clear_selection_form()
            self.last_result_id = None
            self._sync_editor_product(editor.activate(self.current_standard))
            if not self.page.isHidden():
                self._unvisited_editors.discard(editor)
        else:
            self._rebuild_selection_widgets()
            self._refresh_input_table()
        self.readiness_changed.emit()

    def _product_changed(self) -> None:
        editor = self.evaluation_editor()
        if editor is not None:
            editor.select_product(self.page.eval_product.currentData())
            return
        self._refresh_input_table()

    def _set_input_mode(self, mode: InputMode) -> None:
        """Update the hidden request field from the visible mode buttons."""
        index = self.page.eval_mode.findData(mode.value)
        if index < 0:
            return
        self.page.eval_mode.blockSignals(True)
        self.page.eval_mode.setCurrentIndex(index)
        self.page.eval_mode.blockSignals(False)
        self._sync_mode_buttons()
        self._refresh_input_table()

    def _sync_mode_buttons(self) -> None:
        mode = self.page.eval_mode.currentData()
        self.page.direct_mode_button.setChecked(mode == InputMode.DIRECT.value)
        self.page.detail_mode_button.setChecked(mode == InputMode.DETAIL.value)

    def _select_product_by_id(self, product_id: str) -> bool:
        product = next(
            (item for item in (self.current_standard.products if self.current_standard else []) if item.id == product_id),
            None,
        )
        if product is None:
            return False
        hidden_index = self.page.eval_product.findData(product_id)
        if hidden_index < 0:
            return False
        self.page.eval_product.blockSignals(True)
        self.page.eval_product.setCurrentIndex(hidden_index)
        self.page.eval_product.blockSignals(False)
        if not self.page.selection_widgets:
            self._refresh_input_table()
            return True
        levels = self._selection_levels_for_standard()
        for index, (level, combo) in enumerate(self.page.selection_widgets):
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
        return self.page.eval_product.currentData() == product_id

    def _selected_product(self):
        if self.current_standard is None:
            return None
        product_id = self.page.eval_product.currentData()
        return next((product for product in self.current_standard.products if product.id == product_id), None)

    def _refresh_input_table(self) -> None:
        product = self._selected_product()
        mode = InputMode(self.page.eval_mode.currentData())
        self.page.eval_inputs.setRowCount(0)
        if product is None or self.evaluation_editor() is not None:
            return
        definitions = {definition.key: definition for definition in product.input_definitions if mode in definition.modes}
        for indicator in product.indicators:
            definitions.update(
                {definition.key: definition for definition in indicator.input_definitions if mode in definition.modes}
            )
        for definition in definitions.values():
            row = self.page.eval_inputs.rowCount()
            self.page.eval_inputs.insertRow(row)
            values = [definition.key, definition.label, "", definition.unit or "", definition.description or ""]
            for column, value in enumerate(values):
                item = table_item(value)
                if column != 2:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.page.eval_inputs.setItem(row, column, item)
            if definition.choices:
                selector = QComboBox()
                selector.addItem("请选择", "")
                for choice in definition.choices:
                    selector.addItem(choice, choice)
                self.page.eval_inputs.setCellWidget(row, 2, selector)
        self.page.energy_table.setEnabled(mode is InputMode.DETAIL)
        self.page.production_table.setEnabled(mode is InputMode.DETAIL)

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
        for row in range(self.page.eval_inputs.rowCount()):
            key = self.page.eval_inputs.item(row, 0).text()
            selector = self.page.eval_inputs.cellWidget(row, 2)
            if isinstance(selector, QComboBox):
                selected = selector.currentData()
                value = str(selected).strip() if selected not in (None, "") else ""
            else:
                value = self.page.eval_inputs.item(row, 2).text().strip()
            unit = self.page.eval_inputs.item(row, 3).text().strip() or None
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
        for row in range(self.page.energy_table.rowCount()):
            values = [self.page.energy_table.item(row, column).text().strip() if self.page.energy_table.item(row, column) else "" for column in range(10)]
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
        for row in range(self.page.production_table.rowCount()):
            values = [self.page.production_table.item(row, column).text().strip() if self.page.production_table.item(row, column) else "" for column in range(8)]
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
            product_id=self.page.eval_product.currentData(),
            selection_mode=self._selection_mode(),
            input_mode=InputMode(self.page.eval_mode.currentData()),
            inputs=inputs,
            energy_lines=energy_lines,
            production_lines=production_lines,
            organization_name=self.page.eval_organization.text().strip() or None,
            project_name=self.page.eval_project.text().strip() or None,
            notes=self.page.eval_notes.text().strip() or None,
        )

    def calculate_evaluation(self, request: EvaluationRequest | bool | None = None) -> None:
        """执行一次计算，统一处理按钮状态和未预期异常。"""
        if isinstance(request, bool):
            # QPushButton.clicked(bool) 传来的勾选状态，不是评价请求。
            request = None
        if self._calculating:
            return
        self._calculating = True
        self.page.calculate_button.setEnabled(False)
        self.page.calculate_button.setText("正在计算…")
        try:
            self._calculate_evaluation(request)
        except Exception as exc:  # noqa: BLE001 - 兜底，绝不静默
            _LOGGER.exception("计算评价时发生未预期错误")
            QMessageBox.critical(
                self.page,
                "计算失败",
                f"计算未完成（{type(exc).__name__}）。详细信息已写入日志，请重试。",
            )

        finally:
            self._calculating = False
            self.readiness_changed.emit()

    def _calculate_evaluation(self, request: EvaluationRequest | None) -> None:
        editor = self.evaluation_editor(request.standard_id if request is not None else None)
        if editor is not None:
            self.page.eval_results.setRowCount(0)
            self.page.eval_summary.clear()
            previous_id = editor.saved_id
            try:
                target = editor.calculate(self.application, self.current_standard, self._selection_mode(), request)
            finally:
                self.last_result_id = editor.saved_id
                if editor.saved_id is not None and editor.saved_id != previous_id:
                    self.editor_saved.emit(editor)
                    year = period_year(request.notes) if request is not None else editor.year_input.text().strip()
                    if valid_period_year(year):
                        self._evaluation_preferences.setValue("evaluation/statistics_year", year)
                        self._evaluation_preferences.sync()
                        for fresh_editor in self._unvisited_editors:
                            with QSignalBlocker(fresh_editor.year_input):
                                fresh_editor.year_input.setText(year)
                    self.record_saved.emit()
            if target is not None:
                self.page.evaluation_scroll.ensureWidgetVisible(target)
            return
        try:
            request = request or self._collect_request()
            # 普通录入请求固定为 CURRENT。已有程序化调用可显式提交未来版本预览。
            is_preview = request.selection_mode is StandardSelectionMode.FUTURE
            result = self.application.preview_evaluation(request) if is_preview else self.application.evaluate(request)
        except Exception as exc:
            QMessageBox.critical(self.page, "无法计算", friendly_error(exc, "计算和判级"))
            return
        self.last_result_id = None if is_preview else result.evaluation_id
        self.page.eval_results.setRowCount(0)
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
        self.page.eval_summary.setText(f"等级汇总：{summary}（仅统计，不生成总体等级）")
        for item in result.results:
            row = self.page.eval_results.rowCount()
            self.page.eval_results.insertRow(row)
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
                cell = table_item(value, align_right=column in {1, 3, 4, 5, 6, 7, 8})
                if item.grade is Grade.NOT_QUALIFIED:
                    cell.setBackground(Qt.GlobalColor.red)
                self.page.eval_results.setItem(row, column, cell)
        if is_preview:
            QMessageBox.information(self.page, "预览完成", "预览完成：尚未实施标准仅供参考，未保存正式评价记录。")
        else:
            self.record_saved.emit()
            QMessageBox.information(self.page, "计算完成", "单项判级已完成并保存。")

    def _sync_evaluation_actions(self) -> None:
        """保存后的主要动作是查看；重算仍调用原正式用例，明确生成新记录。"""
        busy = self._calculating
        editor = self.evaluation_editor()
        if editor is not None:
            saved = editor.saved_id is not None
            self.page.calculation_save_notice.setVisible(not saved)
            self.page.calculation_save_notice.setText(editor.save_notice)
            label = editor.calculate_label_after_save if saved else editor.calculate_label
        else:
            saved = False
            self.page.calculation_save_notice.setText(EvaluationEditor.save_notice)
            self.page.calculation_save_notice.setVisible(self.current_standard is not None)
            label = "计算并判级"
        repeat = saved and editor.repeat_after_save
        self.page.calculate_button.setMenu(self.page.recalculate_menu if repeat else None)
        if repeat:
            label = "更多操作"
        role = "secondary" if saved else "primary"
        self.page.calculate_button.setText("正在计算…" if busy else label)
        if self.page.calculate_button.property("role") != role:
            self.page.calculate_button.setProperty("role", role)
            self.page.calculate_button.style().unpolish(self.page.calculate_button)
            self.page.calculate_button.style().polish(self.page.calculate_button)

    def _load_request_into_form(self, request: EvaluationRequest) -> bool:
        """Populate the wizard from a saved request without changing its data."""
        # ECQ-RS05 M2 §四：普通界面不再提供版本范围选择。请求里的 ``selection_mode``
        # 仍按原值保留（历史存档/领域层语义不变），只是不再驱动任何界面控件。
        standard_index = self.page.eval_standard.findData(request.standard_id)
        if standard_index < 0:
            # “库里没有”“软件不正式支持”“当前选择方式取不到”是三件事，提示必须区分。
            # 后两种情况的调用方（基于此记录重新评价）在调用本方法之前已经给出模态提示，
            # 因此这里只更新页面上的状态文字：同一件事不说两遍，也不从加载函数里弹框。
            if self.application.get_standard(request.standard_id) is None:
                QMessageBox.warning(self.page, "标准不可用", "该评价使用的标准未安装，无法基于此记录重新评价。")
            elif not supports_formal_evaluation(request.standard_id):
                self.page.eval_standard_status.setText(
                    f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，不能重新发起正式评价；原记录仍可查看。"
                )
            else:
                self.page.eval_standard_status.setText(
                    "该标准当前不在可正式评价的标准列表中，请安装完整的新版本后重试。"
                )
            return False
        self.page.eval_standard.setCurrentIndex(standard_index)
        if not self._select_product_by_id(request.product_id):
            QMessageBox.warning(self.page, "产品不可用", "该评价使用的产品/工序当前不在标准规则中。")
            return False
        mode_index = self.page.eval_mode.findData(request.input_mode.value)
        if mode_index >= 0:
            self.page.eval_mode.setCurrentIndex(mode_index)
        self._sync_mode_buttons()
        self.page.eval_date.setDate(QDate(request.evaluation_date.year, request.evaluation_date.month, request.evaluation_date.day))
        self.page.eval_organization.setText(request.organization_name or "")
        self.page.eval_project.setText(request.project_name or "")
        self.page.eval_notes.setText(request.notes or "")
        editor = self.evaluation_editor(request.standard_id)
        if editor is not None:
            editor.load_request(request)
        self._refresh_input_table()
        input_rows = {self.page.eval_inputs.item(row, 0).text(): row for row in range(self.page.eval_inputs.rowCount())}
        for key, value in request.inputs.items():
            row = input_rows.get(key)
            if row is not None:
                selector = self.page.eval_inputs.cellWidget(row, 2)
                if isinstance(selector, QComboBox):
                    text_value = (
                        "是" if value.value is True else "否" if value.value is False
                        else str(value.value)
                    )
                    index = selector.findData(text_value)
                    if index >= 0:
                        selector.setCurrentIndex(index)
                else:
                    self.page.eval_inputs.item(row, 2).setText(str(value.value))
                self.page.eval_inputs.item(row, 3).setText(value.unit or "")
        self.page.energy_table.setRowCount(0)
        for line in request.energy_lines:
            append_table_row(
                self.page.energy_table,
                [
                    line.line_id, line.energy_name, line.category_key or "", line.direction,
                    str(line.amount), line.unit, str(line.standard_coal_coefficient),
                    line.coefficient_unit, str(line.allocation_ratio), line.source_note or "",
                ],
            )
        self.page.production_table.setRowCount(0)
        for line in request.production_lines:
            append_table_row(
                self.page.production_table,
                [
                    line.line_id, line.product_name, line.category_key or "", str(line.quantity),
                    line.unit, str(line.conversion_factor), "是" if line.qualified else "否", line.source_note or "",
                ],
            )
        return True

    def open_selected_standard_source(self) -> None:
        """新建评价页 / 标准依据：打开当前所选标准的官方来源页面。"""

        standard_id = self.page.eval_standard.currentData()
        if not standard_id:
            QMessageBox.warning(self.page, "未选择标准", "请先选择标准后再查看标准原文。")
            return
        self.source_requested.emit(standard_id)

    def start_formal_evaluation(self) -> None:
        evaluable = self._formally_evaluable_standards()
        if not evaluable:
            QMessageBox.information(self.page, "暂无可正式评价的标准", NO_FORMAL_STANDARD_MESSAGE)
            return
        self.open_for_standard(self.page.eval_standard.currentData() or evaluable[0].id)

    def open_for_standard(self, standard_id: str | None) -> bool:
        """在「新建评价」中选中 ``standard_id``；范围之外的标准不提供评价入口。

        返回 ``True`` 表示已经带着该标准进入「新建评价」页面。
        """

        if not supports_formal_evaluation(standard_id):
            QMessageBox.information(
                self.page,
                FORMAL_EVALUATION_UNSUPPORTED_LABEL,
                f"该标准{FORMAL_EVALUATION_UNSUPPORTED_LABEL}，本版本不能发起正式评价；"
                "标准原文仍可在标准库中查看。",
            )
            return False
        if self.page.eval_standard.currentData() == standard_id:
            self.navigation_requested.emit()
            return True
        self.refresh_standard_combo()
        combo_index = self.page.eval_standard.findData(standard_id)
        if combo_index < 0:
            QMessageBox.warning(
                self.page,
                "标准不可用",
                "该标准当前不在可正式评价的标准列表中，请安装完整的新版本后重试。",
            )
            return False
        self.page.eval_standard.setCurrentIndex(combo_index)
        self.navigation_requested.emit()
        return True
