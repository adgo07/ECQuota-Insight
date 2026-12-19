"""焦炭的正式评价表单、目录限值与保存结果呈现。"""

import logging

from uebench.application.coke_records import (
    PRODUCTS, CokeRecordSaveError, IncompleteCokeEvaluationError, is_adopted_snapshot,
)
from uebench.domain.coke_rules import parse_rule_parameters

from .standard_editors import DesktopStandardAdapter, EvaluationEditor, StandardRequirements
from .gb21342_form import CokeForm
from .sectioned_report import structured_history_html


_LOGGER = logging.getLogger(__name__)


class CokeEditor(EvaluationEditor):
    save_notice = "最高等级可确定时自动生成一条对标记录"
    rule_unavailable = "本机缺少配套焦炭规则，请安装完整的新版本。"
    rule_adopted = staticmethod(is_adopted_snapshot)

    def __init__(self):
        super().__init__()
        self.form = CokeForm()
        self._has_calculated = False
        self.year_input = self.form.fields["year"]
        self.notice = self.form.notice
        self.view_record = self.form.view_record
        self.export_word = self.form.export_word

    def clear_result(self):
        self.form.result = None
        self.form.output.clear()
        self.form.output.hide()
        self.form.details_toggle.hide()
        self.form.details.hide()
        self.form.details_toggle.setChecked(False)
        self.form.details.clear()

    def invalidate(self):
        self.set_saved()
        self.clear_result()
        self.notice.setText(self.stale_notice if self._has_calculated else "")
        return self.selected_product_id()

    def activate(self, standard):
        self._has_calculated = False
        return self.invalidate()

    def selected_product_id(self):
        return PRODUCTS.get(self.form.choices["oven_type"].currentData())

    def select_product(self, product_id):
        oven = next((key for key, product in PRODUCTS.items() if product == product_id), None)
        combo = self.form.choices["oven_type"]
        combo.setCurrentIndex(combo.findData(oven))

    def collect_request(self, selection_mode):
        return self.form.collect_request(selection_mode)

    def calculate(self, application, standard, selection_mode, request):
        self._has_calculated = True
        try:
            request = request or self.collect_request(selection_mode)
            fingerprint = self.begin(request)
            if fingerprint is None:
                return None
            result = application.evaluate(request)
        except IncompleteCokeEvaluationError as exc:
            self.form.display_saved_result(exc.preview_result, request, exc.rule_snapshot)
            self.notice.setText(str(exc))
            return None
        except CokeRecordSaveError as exc:
            _LOGGER.exception("焦炭记录保存失败，保留本次计算预览")
            self.form.display_saved_result(exc.preview_result, request, exc.rule_snapshot)
            self.notice.setText(str(exc))
            return self.notice
        except (ValueError, TypeError, LookupError) as exc:
            self.clear_result()
            self.notice.setText("未生成记录：" + str(exc))
            target = self.form.locate_error(str(exc))
            return target if target is not None else self.notice
        except Exception:
            _LOGGER.exception("焦炭计算或保存失败")
            self.clear_result()
            self.notice.setText("计算或保存失败，尚未生成记录，请重试。")
            return None
        self.set_saved(result.evaluation_id, fingerprint)
        self.notice.setText("已生成一条对标记录。")
        snapshot = standard
        if request.coke_payload.get("flows") and (
            snapshot is None or snapshot.snapshot_sha256() != result.rule_snapshot_sha256
        ):
            snapshot = None
            try:
                record = application.get_evaluation(result.evaluation_id)
                if record is not None:
                    request, _, snapshot = record
            except Exception:
                _LOGGER.exception("焦炭已保存能流依据读取失败：%s", result.evaluation_id)
        self.form.display_saved_result(result, request, snapshot)
        return self.notice



def coke_requirements(standard):
    header = "焦炭产品类型"
    if not is_adopted_snapshot(standard):
        return StandardRequirements(CokeEditor.rule_unavailable, header, ())
    ovens = parse_rule_parameters(standard.coke_rule_parameters).assessment["ovens"]
    ovens_by_product = {product_id: oven for oven, product_id in PRODUCTS.items()}
    rows = tuple(
        (product.selection_values.get("coal_type", product.name), indicator.name, indicator.unit,
         *ovens[ovens_by_product[product.id]]["bases"])
        for product in standard.products for indicator in product.indicators
    )
    return StandardRequirements("表1基本限值。焦炉条件和原料参数的修正按第5.3条计算。", header, rows)


DESKTOP_ADAPTER = DesktopStandardAdapter(
    editor=CokeEditor,
    requirements=coke_requirements,
    scope_text="适用于常规焦炉生产企业焦炭单位产品能耗的计算、考核及新建、改扩建项目的能耗控制。",
    report_filename="焦炭能耗对标报告.docx",
    history_html=structured_history_html,
)
