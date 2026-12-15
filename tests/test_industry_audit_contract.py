"""跨标准验收：能力范围、输入语义、历史和对外报告。"""
from decimal import Decimal
import json
from pathlib import Path

import pytest
from docx import Document

from uebench.application.cement_trial import trial_definition
from uebench.application.evaluation_support import standard_confirmation_message, supports_formal_evaluation
from uebench.application.industry_benchmark import IndustrySnapshot, assess, load_rules
from uebench.application.product_scope import is_in_product_scope
from uebench.domain.models import StandardDefinition
from uebench.infrastructure.word_report import WordReportWriter
from uebench.ui.presentation import software_support_text


ROOT = Path(__file__).resolve().parents[1]
# 独立列举每个标准版本的产品入口，覆盖随包基线与配套目录。
TRIAL = set("""21252-2023 21256-2025 21257-2024 21258-2024 21340-2019
21341-2022 21343-2023 21344-2023 21345-2024 21346-2022 21347-2023 21350-2023
21351-2023 21370-2017 25323-2023 25324-2022 29140-2024 29141-2012 29141-2024
29145-2023 29435-2012 29435-2025 29436-2023 29438-2012 29445-2025 29447-2022
29447-2026 29448-2022 29449-2024 29450-2012 29995-2024 30180-2024 30182-2013
30183-2013 30184-2013 30185-2025 30251-2024 30526-2019 30530-2024 31335-2024
31823-2021 31825-2024 31830-2024 32032-2024 32044-2015 32047-2025 32051-2024
33654-2017 36887-2018 36888-2018 36889-2025 36890-2018 36891-2018 36892-2018
38263-2019 40877-2021 40878-2021 45246-2025 45247-2025 45549-2025 46029-2025
47835-2026""".split())
CEMENT_TRIAL = {"16780-2021"}
FORMAL = {"21342-2025", "29446-2019"} | CEMENT_TRIAL
DEFINITION_DIRS = (
    ROOT / "data/definitions",
    ROOT / "src/uebench/resources/edition_catalogue",
)


def definition(number):
    for directory in DEFINITION_DIRS:
        path = directory / f"gb-{number}.json"
        if path.is_file():
            return StandardDefinition.model_validate_json(path.read_bytes())
    pytest.fail(f"缺少 GB {number} 的标准定义")


def test_review_inventory_matches_every_definition():
    inventory = [p.stem[3:] for directory in DEFINITION_DIRS for p in directory.glob("gb-*.json")]
    expected = TRIAL | CEMENT_TRIAL | FORMAL
    assert len(inventory) == 65 and set(inventory) == expected
    assert len(TRIAL) + len(FORMAL) == len(expected) == 65
    assert {number for number in inventory if is_in_product_scope(definition(number))} == expected


@pytest.mark.parametrize("number", sorted(TRIAL | CEMENT_TRIAL | FORMAL))
def test_public_routes_and_status_are_consistent(number):
    std = definition(number)
    assert supports_formal_evaluation(std) == (number in FORMAL)
    if number in TRIAL:
        assert "试算" in software_support_text(std)
        assert "试算" in standard_confirmation_message(std)
        assert load_rules(std)[0]["source_sha256"] == std.source_sha256
    elif number in CEMENT_TRIAL:
        assert software_support_text(std) == "正式评价"
        message = standard_confirmation_message(std)
        assert "V1.2" in message and "分线试算" in message
        candidate = trial_definition(std)
        assert candidate.rule_revision == 3 and candidate.source_sha256 == std.source_sha256
        with pytest.raises(ValueError, match="尚未提供"):
            load_rules(std)
    else:
        assert software_support_text(std) == "正式评价"


def test_snapshot_retains_input_mode_rule_key_and_limit_direction(tmp_path):
    # 同一聚甲醛值不是同一用途：现有企业限定值2800和新建准入值2100。
    for key, criterion, expected in (("polyoxymethylene-existing", "限定值", "符合限定值"),
                                     ("polyoxymethylene-new", "准入值", "未达到准入值")):
        result = assess(definition("29438-2012"), key, {key: {"value": "2300.000"}}, confirmed=True)
        restored = IndustrySnapshot.model_validate_json(result.model_dump_json())
        item = restored.results[0]
        assert (restored.group_key, item.row_key, item.input_mode) == (key, key, "direct")
        assert item.grade == expected and item.criterion == criterion
        assert "≤" in item.limits_text()
        assert item.comparison == "lte"
        word = Document(WordReportWriter().write_industry(restored, tmp_path / f"{key}.docx"))
        assert any(item.limits_text() in p.text for p in word.paragraphs)


@pytest.mark.parametrize("key", ["map-powder-slurry", "dap-granular-traditional", "urea-electric"])
def test_phosphate_note_only_for_relevant_products(key, tmp_path):
    from PySide6.QtWidgets import QApplication, QLabel
    from uebench.ui.industry_benchmark import IndustryDialog, ResultDialog

    app = QApplication.instance() or QApplication([])
    standard = definition("21344-2023")
    writer = WordReportWriter()
    dialog = IndustryDialog(standard, writer)
    dialog.product.setCurrentIndex(dialog.product.findData(key))
    assert not dialog.trial_actions[1].isDefault()
    snapshot = assess(standard, key, {key: {"value": "140"}}, confirmed=True, period="2025年")
    assert Decimal(snapshot.results[0].actual) == 140
    result = ResultDialog(snapshot, writer, dialog)
    expected = key != "urea-electric"
    for surface in (dialog.scroll, result):
        assert any("扣减11%" in label.text() for label in surface.findChildren(QLabel)) == expected
    report = Document(writer.write_industry(snapshot, tmp_path / "试算.docx"))
    assert any("扣减11%" in p.text for p in report.paragraphs) == expected
    dialog.deleteLater()
    app.processEvents()


def test_ambiguous_input_cannot_silently_override_direct_value():
    key = "polyoxymethylene-existing"
    with pytest.raises(ValueError, match="直接值.*明细|明细.*直接值"):
        assess(definition("29438-2012"), key,
               {key: {"value": "999999", "detail": {"energy_in": "100", "energy_out": "0", "output": "1"}}},
               confirmed=True)


def test_legacy_snapshot_can_be_read_without_inventing_operator_or_input_mode():
    # 旧记录只有展示文本；不从现行规则反推存档时未写入的信息。
    legacy = dict(format_version="uebench.industry.1", standard_id="gb-36888-2018",
                  standard_number="GB 36888-2018", title="预拌混凝土", source_sha256="a"*64,
                  rule_revision="old", calculator_version="industry-benchmark-v1",
                  numeric_contract_version="v1", numeric_profile_id="historical",
                  evaluated_at="2026-10-01", organization="", period="", results=[
                      dict(label="预拌混凝土", metric="生产能耗", unit="kgce/m³", actual="0.70",
                           limits=["0.30","0.70","1.10"],grade="2级",basis="原有口径",reference="表1",inputs={})])
    item = IndustrySnapshot.model_validate_json(json.dumps(legacy)).results[0]
    assert item.grade == "2级" and item.input_mode is None and item.comparison is None
    assert "≤" not in item.limits_text()



@pytest.mark.parametrize("period,expected", [
    ("2024年", "早于"), ("2025年", "跨越"), ("2025-04", "早于"),
    ("2025年5月", ""), ("2025-05-01至2025-05-31", ""),
])
def test_edition_effective_date_follows_the_reporting_period(period, expected, tmp_path):
    # GB29140-2024 实施日 2025-05-01。按年录入时不能把本版限值用于整个过渡年。
    std = definition("29140-2024")
    row = "ammonia-light"
    record = assess(std, row, {row: {"value": "300"}}, confirmed=True, period=period)
    assert record.results[0].actual == "300"
    if expected:
        assert expected in record.period_note and "2025-05-01" in record.period_note
        restored = IndustrySnapshot.model_validate_json(record.model_dump_json())
        report = Document(WordReportWriter().write_industry(restored, tmp_path / "期间核对.docx"))
        assert any(restored.period_note in par.text for par in report.paragraphs)
    else:
        assert not record.period_note


def test_invalid_numeric_input_is_isolated_within_a_multi_metric_record():
    from decimal import Decimal

    entries = {
        "calcium-carbide-energy": {"detail": dict(output="80", gas_yield="375",
                                                   energy_in=Decimal("88400"), energy_out=6000)},
        "calcium-carbide-electricity": {"detail": dict(output="80", gas_yield="375",
                                                       electricity=305900.0, calcium="88.4")},
    }
    result = assess(definition("21343-2023"), "calcium-carbide", entries, confirmed=True)
    energy, electricity = result.results
    assert (energy.actual, energy.grade) == ("824", "3级")
    assert "88400" in energy.inputs.values()
    assert electricity.grade == "暂不能判定" and electricity.actual == "—"
