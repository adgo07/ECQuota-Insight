"""焦炭主应用表单；沿用预览采集与展示，不承载业务算术。"""
from datetime import date
from types import SimpleNamespace
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QScrollArea
from uebench.domain.models import EvaluationRequest, InputMode
from uebench.application.coke_records import input_payload, PRODUCTS, STANDARD_ID
from uebench.application.gb29446 import GB29446_PERIOD_OPTIONS, encode_period_notes, valid_period_year
from .coke_preview import CokePreviewPage


def _saved_namespace(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{k:_saved_namespace(v) for k,v in value.items()})
    if isinstance(value, list):
        return [_saved_namespace(v) for v in value]
    return value


class CokeForm(CokePreviewPage):
    changed = Signal()

    def __init__(self):
        super().__init__(embedded=True)
        self.title.setText("焦炭能耗对标")
        self.calculate.hide()  # 主应用固定动作区统一发起计算。
        self.scope_notice.setText("最高等级待确定或不适用时，仅显示预览。")
        self.view_record = QPushButton("查看对标记录")
        self.export_word = QPushButton("导出报告（Word）")
        actions = QHBoxLayout()
        actions.addStretch()
        for button in (self.view_record, self.export_word):
            button.setEnabled(False)
            actions.addWidget(button)
        self.layout().addLayout(actions)

    def invalidate(self, *_):
        super().invalidate()
        self.changed.emit()

    def collect_request(self, selection_mode):
        name = self.fields["object_name"].text().strip()
        year = self.fields["year"].text().strip()
        period = self.fields["period"].text().strip()
        if not name:
            self.fields["object_name"].setFocus()
            raise ValueError("请填写企业名称")
        if not valid_period_year(year):
            self.fields["year"].setFocus()
            raise ValueError("请填写四位统计年度")
        if not period:
            self.fields["period"].setFocus()
            raise ValueError("请填写统计期")
        assessment = self.collect()
        product = PRODUCTS.get(assessment.oven_type)
        if product is None:
            self.choices["oven_type"].setFocus()
            raise ValueError("请选择焦炉类型")
        return EvaluationRequest(evaluation_date=date.today(), standard_id=STANDARD_ID,
            product_id=product, selection_mode=selection_mode, input_mode=InputMode.DETAIL,
            inputs={}, organization_name=name,
            notes=encode_period_notes(period if period in GB29446_PERIOD_OPTIONS[:-1] else "自定义",
                                      period, "", year=year),
            coke_payload=input_payload(assessment, flow_result=self.flow_result,
                                       heating_hours=self.collect_heating_hours()))

    def display_saved_result(self, result, request, snapshot):
        saved = _saved_namespace(result.coke_payload["assessment"])
        saved.numeric_profile_id = result.numeric_profile_id
        saved.numeric_contract_version = result.numeric_contract_version
        flows = request.coke_payload.get("flows")
        heating_hours = request.coke_payload.get("heating_hours")
        if snapshot is None:
            self.show_result(saved, None, {}, heating_hours)
            if flows:
                self.details.append("能流折标依据暂时无法读取。")
        else:
            flow_reference = (snapshot.coke_rule_parameters or {}).get("flow_reference", {})
            self.show_result(saved, flows, flow_reference, heating_hours)

    def locate_error(self, message):
        from uebench.domain.gb21342 import LABELS, MIXED_GAS_HOURS_LABEL, TOTAL_HEATING_HOURS_LABEL
        labels = {**LABELS, "dry_volatile_pct":"干基挥发分", "total_moisture_pct":"全水分",
                  "oven_age_years":"炉龄", "mixed_gas_hours":MIXED_GAS_HOURS_LABEL,
                  "total_heating_hours":TOTAL_HEATING_HOURS_LABEL,
                  "object_name":"企业名称", "year":"统计年度", "period":"统计期"}
        target = next((self.fields[key] for key,label in labels.items() if label in message), None)
        if target is not None:
            target.setFocus()
            for scroll in self.findChildren(QScrollArea):
                scroll.ensureWidgetVisible(target)
        return target
