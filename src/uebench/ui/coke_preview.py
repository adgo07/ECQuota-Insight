"""焦炭隔离预览页。普通正式流程不注册此页，不写记录。"""
from dataclasses import asdict
from datetime import date
from decimal import Decimal, localcontext
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QFormLayout, QGroupBox, QLabel, QLineEdit,
    QPushButton, QScrollArea, QTextBrowser,
)
from .wheel_safe_combo import WheelSafeComboBox
from .numeric_feedback import DecimalField
from .standard_editors import EvaluationEditor
from uebench.application.benchmark_display import RESULT_INK, result_tone
from uebench.application.coke_reporting import (
    coke_flow_report_fields, coke_flow_report_warnings, coke_heating_report_fields,
)
from uebench.application.reporting import _display_two_places, upper_limit_comparison
from uebench.application.gb21342 import preview_coke
from uebench.domain.coke_flows import normalize_energy, verified_flow_reference_payload
from .coke_flows_form import CokeFlowsForm
from .result_checks import COKE_CHECK, quantity_check
from uebench.domain.models import GRADE_LABELS, Grade
from uebench.domain.gb21342 import (
    CokeAssessmentInput, ExternalServicesStatus, LABELS,
    MIXED_GAS_HOURS_LABEL, TOTAL_HEATING_HOURS_LABEL, mixed_gas_time_ratio, _declared_context,
)


def result_html(result, flow_warnings=()):
    def number(value):
        return "待确定" if value is None else _display_two_places(Decimal(str(value)))
    energy = result.energy
    rows = "".join(
        f"<tr><td>{escape(GRADE_LABELS[level.grade])}</td><td>{number(level.threshold)}</td>"
        f"<td>{'待确定' if level.matched is None else '满足' if level.matched else '不满足'}</td>"
        f"<td>{escape('；'.join(level.undetermined_reasons))}</td></tr>"
        for level in result.levels
    )
    check = ""
    if result.grade not in {Grade.INCOMPLETE, Grade.NOT_APPLICABLE}:
        check = quantity_check(energy.evaluation_energy_kgce_per_t, (level.threshold for level in result.levels),
                               "kgce/t", COKE_CHECK)
    warnings = "<br>".join(escape(w) for w in (*result.warnings, *flow_warnings, check) if w)
    warning_text = f"<p>{warnings}</p>" if warnings else ""
    comparison = upper_limit_comparison(energy.evaluation_energy_kgce_per_t, result.grade,
                                        {level.grade: level.threshold for level in result.levels}, "kgce/t")
    grade = GRADE_LABELS[result.grade]
    return (
        f"<h2 style='color:{RESULT_INK[result_tone(grade)]}'>{escape(grade)}</h2>"
        f"<p>{escape(comparison)}</p><p>GB 21342—2025 第4章表1、第5.3条表2</p>"
        f"<p>实际能耗：{number(energy.actual_energy_kgce_per_t)} kgce/t<br>"
        f"外属调整：{number(energy.adjustment_kgce_per_t)} kgce/t<br>"
        f"评价能耗：{number(energy.evaluation_energy_kgce_per_t)} kgce/t</p>"
        f"{warning_text}"
        f"<table cellspacing='10'><tr><th>等级</th><th>修正限额（kgce/t）</th>"
        f"<th>比较结果</th><th>待确定原因</th></tr>{rows}</table>"
    )


def trace_text(result, step):
    """普通计算依据使用业务名称；原始表达式仍保留在Domain快照。"""
    inputs = result.inputs
    values = {**LABELS, "oven_type":"焦炉类型", "heating_fuel":"加热燃料",
              "mixed_gas_ratio":"混合煤气使用时间比例", "dry_volatile_pct":"干基挥发分",
              "total_moisture_pct":"全水分", "oven_age_years":"炉龄",
              "quenching_method":"熄焦方式", "conventional_oven":"常规焦炉适用事实"}
    choices = {"top_charging":"顶装焦炉", "stamp_charging":"捣固焦炉", "coke_oven_gas":"焦炉煤气",
               "mixed_gas":"混合煤气", "other":"其他", "unknown":"待确定",
               "dry":"干熄焦", "wet":"湿熄焦", "mixed":"干湿并存", "True":"是", "False":"否"}
    if step.label == "最终级别":
        return "最终级别：" + GRADE_LABELS[result.grade]
    value = "待确定" if step.value is None else choices.get(str(step.value), str(step.value))
    if step.expression == "mixed_gas_ratio" and inputs.heating_fuel != "mixed_gas":
        value = "不适用"
    if step.expression in values:
        return f"{step.label}：{value} {step.unit or ''}".strip()
    expressions = {
        "净能量":"原料煤携带有效能量＋加工耗能－焦炭产品携带能量－化工产品携带能量－回收有效能量",
        "实际单位能耗":"净能量÷干全焦产量",
        "外属调整":"煤气净化及废水处理外属情况",
        "外属调整未定":"外属情况待确认",
        "调整后评价能耗":"实际单位能耗＋外属调整",
        "燃料修正":"焦炉煤气基准",
        "挥发分修正":"表2精确节点",
        "炉龄修正":"按炉龄区间取值",
        "熄焦修正":"干熄焦为0；湿熄焦仅3级取46.46",
    }
    expression = expressions.get(step.label)
    if step.label == "修正量":
        expression = step.expression
        symbols = {"F":"燃料修正", "V":"挥发分修正", "M":"水分修正", "Q":"熄焦修正", "A":"炉龄修正"}
        if expression.startswith("L"):
            left, right = expression.split("=", 1)
            expression = left[1:]+"级修正限额＝"+"＋".join(symbols.get(part, part) for part in right.split("+"))
        elif expression.startswith("M="):
            expression = "水分修正＝" + expression[2:].replace("Mt", "全水分")
        elif expression.startswith("F="):
            expression = "燃料修正＝" + expression[2:]
        elif expression.startswith("相邻线性插值"):
            expression = "挥发分修正（表2）" + expression
    elif step.label == "修正未定":
        expression = {"F":"燃料条件待确认", "V":"挥发分待确认", "M":"水分待确认",
                      "A":"炉龄待确认", "Q":"熄焦条件待确认"}.get(step.expression.split(";")[0], "条件待确认")
    elif step.label.endswith("级比较"):
        expression = "评价能耗不大于该级修正限额"
        value = {"是":"满足", "否":"不满足"}.get(value, value)
    return f"{step.label}：{expression or '按保存的标准依据计算'} = {value} {step.unit or ''}".strip()


class CokePreviewPage(QWidget):
    def __init__(self, preview=preview_coke, *, embedded=False):
        super().__init__()
        self.preview = preview
        self.result = None
        self.fields, self.choices = {}, {}
        outer = QVBoxLayout(self)
        scroll = None if embedded else QScrollArea()
        if scroll is not None:
            scroll.setWidgetResizable(True)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(28, 24, 28, 24)
        body.setSpacing(16)
        self.title = title = QLabel("焦炭能耗计算预览")
        title.setProperty("class", "pageTitle")
        body.addWidget(title)
        self.scope_notice = QLabel("GB 21342—2025 · 预览不生成对标记录")
        self.scope_notice.setWordWrap(True)
        body.addWidget(self.scope_notice)

        def section(title):
            group = QGroupBox(title)
            form = QFormLayout(group)
            form.setSpacing(12)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            body.addWidget(group)
            return form

        def field(form, key, label, **numeric):
            name = label.text() if isinstance(label, QLabel) else label
            edit = DecimalField(name, **numeric) if numeric else QLineEdit()
            edit.setObjectName("coke_" + key)
            edit.setAccessibleName(name)
            caption = label if isinstance(label, QLabel) else QLabel(label)
            caption.setBuddy(edit)
            edit.textChanged.connect(self.invalidate)
            self.fields[key] = edit
            form.addRow(caption, edit.feedback_widget if numeric else edit)
            return edit

        def choice(form, key, label, options):
            combo = WheelSafeComboBox()
            combo.setAccessibleName(label)
            for text, value in options:
                combo.addItem(text, value)
            combo.currentIndexChanged.connect(self.invalidate)
            self.choices[key] = combo
            form.addRow(label, combo)
            return combo

        form = section("评价对象")
        field(form, "object_name", "企业名称" if embedded else "对象名称")
        if embedded:
            field(form, "year", "统计年度").setText(str(date.today().year))
        period = field(form, "period", "统计期")
        if embedded:
            period.setPlaceholderText("可选全年、月份，或直接输入自定义统计期")
        choice(form, "oven_type", "焦炉类型", [("请选择", None), ("顶装焦炉", "top_charging"), ("捣固焦炉", "stamp_charging")])
        choice(form, "conventional_oven", "是否常规焦炉", [("待确定", None), ("是", True), ("否", False)])
        form = section("能量与产量")
        self.energy_mode = choice(form, "energy_mode", "录入方式", [("已折标分项能量", "totals"), ("原始能流明细", "flows")])
        self.energy_mode.currentIndexChanged.connect(self.update_energy_mode)
        self.totals_hint = QLabel("kgce 为千克标准煤，1 tce（吨标准煤）= 1000 kgce。无发生量的分量填 0。")
        self.totals_hint.setWordWrap(True)
        form.addRow(self.totals_hint)
        self.energy_labels = {}
        for key, label in LABELS.items():
            self.energy_labels[key] = QLabel(label + ("（t）" if key == "dry_coke_output_t" else "（kgce）"))
            field(form, key, self.energy_labels[key], required=True,
                  domain="positive" if key == "dry_coke_output_t" else None)
        self.flows_form = CokeFlowsForm()
        self.flows_form.changed.connect(self.invalidate)
        form.addRow(self.flows_form)
        form = section("生产条件")
        fuel = choice(form, "heating_fuel", "加热燃料", [("请选择", None), ("焦炉煤气", "coke_oven_gas"), ("混合煤气", "mixed_gas"), ("其他", "other"), ("待确定", "unknown")])
        hours_labels = {"mixed_gas_hours": MIXED_GAS_HOURS_LABEL, "total_heating_hours": TOTAL_HEATING_HOURS_LABEL}
        self.heating_labels = {key: QLabel(f"{label}（h）") for key, label in hours_labels.items()}
        for key, caption in self.heating_labels.items():
            domain = "positive" if key == "total_heating_hours" else "nonnegative"
            field(form, key, caption, domain=domain, required=True).textChanged.connect(self.update_conditions)
        self.ratio_label = QLabel("混合煤气使用时间占比（%）")
        self.ratio = QLineEdit()
        self.ratio.setReadOnly(True)
        self.ratio.setAccessibleName(self.ratio_label.text())
        self.ratio_label.setBuddy(self.ratio)
        form.addRow(self.ratio_label, self.ratio)
        self.heating_notice = QLabel("两项时长须采用同一评价对象和统计期。")
        self.heating_notice.setWordWrap(True)
        form.addRow(self.heating_notice)
        fuel.currentIndexChanged.connect(self.update_conditions)
        field(form, "dry_volatile_pct", "干基挥发分（%）", minimum=0, maximum=100)
        field(form, "total_moisture_pct", "全水分（%）", minimum=0, maximum=100)
        field(form, "oven_age_years", "炉龄（年）", domain="nonnegative")
        choice(form, "quenching_method", "熄焦方式", [("请选择", None), ("干熄焦", "dry"), ("湿熄焦", "wet"), ("干湿并存", "mixed"), ("待确定", "unknown")])
        form = section("外属情况")
        for key, label in (("purification", "煤气净化"), ("wastewater", "废水处理")):
            choice(form, key, label, [("待确定", None), ("不外属，或能耗已计入", False), ("全部外属且能耗未计入", True)])
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        body.addWidget(self.notice)
        self.calculate = QPushButton("计算预览")
        self.calculate.setProperty("role", "primary")
        self.calculate.clicked.connect(self.run_preview)
        body.addWidget(self.calculate)
        self.output = QTextBrowser()
        self.output.setAccessibleName("焦炭能耗对标结果")
        self.output.setMinimumHeight(310)
        body.addWidget(self.output)
        self.details_toggle = QPushButton("展开计算依据与版本")
        self.details_toggle.setCheckable(True)
        self.details = QTextBrowser()
        self.details.setAccessibleName("焦炭能耗计算依据与版本")
        self.details.setMinimumHeight(240)
        self.details.hide()
        self.details_toggle.toggled.connect(self.toggle_details)
        body.addWidget(self.details_toggle)
        body.addWidget(self.details)
        if embedded:
            outer.addWidget(content)
        else:
            scroll.setWidget(content)
            outer.addWidget(scroll)
        self.update_conditions()
        self.update_energy_mode()

    def update_energy_mode(self):
        totals = self.energy_mode.currentData() == "totals"
        self.totals_hint.setVisible(totals)
        for key in LABELS:
            if key != "dry_coke_output_t":
                self.fields[key].feedback_widget.setVisible(totals)
                self.energy_labels[key].setVisible(totals)
        self.flows_form.setVisible(not totals)

    def toggle_details(self, expanded):
        self.details.setVisible(expanded)
        self.details_toggle.setText("收起计算依据与版本" if expanded else "展开计算依据与版本")

    def update_conditions(self):
        hours = self.collect_heating_hours()
        visible = hours is not None
        for key, caption in self.heating_labels.items():
            caption.setVisible(visible)
            self.fields[key].feedback_widget.setVisible(visible)
        for widget in (self.ratio_label, self.ratio, self.heating_notice):
            widget.setVisible(visible)
        self.ratio.clear()
        if visible:
            self.heating_notice.setText("两项时长须采用同一评价对象和统计期。")
            try:
                ratio = mixed_gas_time_ratio(**hours)
            except ValueError as exc:
                self.heating_notice.setText(str(exc))
            else:
                if ratio is not None:
                    with localcontext(_declared_context()):
                        self.ratio.setText(str(ratio * 100))

    def collect_heating_hours(self):
        if self.choices["heating_fuel"].currentData() != "mixed_gas":
            return None
        return {key: self.fields[key].text().strip() or None for key in self.heating_labels}

    def invalidate(self, *_):
        if self.result is not None:
            self.result = None
            self.notice.setText(EvaluationEditor.stale_notice)
            self.output.clear()
            self.details.clear()

    def collect(self):
        values = {key: edit.text().strip() or None for key, edit in self.fields.items()}
        facts = [self.choices[key].currentData() for key in ("purification", "wastewater")]
        status = (ExternalServicesStatus.BOTH_EXTERNAL_EXCLUDED if all(v is True for v in facts)
                  else ExternalServicesStatus.INCLUDED_OR_NOT_EXTERNAL if all(v is False for v in facts)
                  else ExternalServicesStatus.PARTIAL_OR_UNKNOWN)
        mode = self.energy_mode.currentData()
        flows, zeros = self.flows_form.collect() if mode == "flows" else (None, ())
        energy, self.flow_result = normalize_energy(mode=mode,
            totals={key: values[key] for key in LABELS if key != "dry_coke_output_t"} if mode == "totals" else None,
            flows=flows, zero_components=zeros, dry_coke_output_t=values["dry_coke_output_t"], external_services_status=status)
        parameters = {key: combo.currentData() for key, combo in self.choices.items()
                      if key not in {"purification", "wastewater", "energy_mode"}}
        hours = self.collect_heating_hours()
        ratio = mixed_gas_time_ratio(**hours) if hours is not None else None
        return CokeAssessmentInput(energy=energy, **parameters, mixed_gas_ratio=ratio,
            **{key: values[key] for key in ("dry_volatile_pct", "total_moisture_pct", "oven_age_years")})

    def show_result(self, result, flows, flow_reference, heating_hours=None):
        self.result = result
        flow_warnings = coke_flow_report_warnings(flows)
        self.output.setHtml(result_html(self.result, flow_warnings))
        r = self.result
        input_fields = (*coke_heating_report_fields(heating_hours), *coke_flow_report_fields(flows, flow_reference))
        self.details.setPlainText("\n".join([
            r.source_location, f"数值配置：{r.numeric_profile_id}",
            f"计算器版本：{r.calculator_version}", f"规则版本：{r.rule_revision}",
            *[trace_text(r, s) for s in r.calculation_trace],
            *(f"{field.label}：{field.value} {field.unit}".rstrip() for field in input_fields),
        ]))

    def run_preview(self):
        self.calculate.setEnabled(False)
        self.result = None
        self.output.clear()
        self.details.clear()
        try:
            self.result = self.preview(self.collect())
            flows = asdict(self.flow_result) if self.flow_result else None
            self.show_result(self.result, flows, verified_flow_reference_payload() if flows else {},
                             self.collect_heating_hours())
            self.notice.setText("预览完成，不生成记录。")
        except ValueError as exc:
            self.notice.setText("请检查输入：" + str(exc))
        finally:
            self.calculate.setEnabled(True)
