"""应用产品范围与旧标准库内容的兼容。"""

from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from uebench.application import evaluation_support
from uebench.application.facade import ApplicationFacade
from uebench.application.industry_benchmark import load_rules
from uebench.application.product_scope import OUTSIDE_SCOPE_MESSAGE, is_in_product_scope
from tests.support.contexts import create_isolated_context
from uebench.domain.models import EvaluationRequest, InputMode, StandardDefinition, StandardSelectionMode
from uebench.infrastructure.database import ImportBatchRow
from uebench.infrastructure.excel import STATUS_VALIDATED


ROOT = Path(__file__).resolve().parents[1]
LEGACY_ID = "gb-47834-2026"
LEGACY_MIXED_PACKAGE = ROOT / "tests/fixtures/standard-packages/2026.11-published.1.uebench"


def _load(standard_id):
    if standard_id == LEGACY_ID:
        with ZipFile(LEGACY_MIXED_PACKAGE) as archive:
            return StandardDefinition.model_validate_json(archive.read("definitions/gb-47834-2026-2026.json"))
    path = ROOT / "data" / "definitions" / f"{standard_id}.json"
    return StandardDefinition.model_validate_json(path.read_bytes())


@pytest.mark.parametrize(("number", "title"), [
    ("GB 99999-2026", "晶体硅光伏组件和逆变器能效限定值及能效等级"),
    ("GB 47834—2026", "测试产品单位产品能源消耗限额"),
    ("GB/T 99999-2026", "使用单位产品限额数据核算碳排放"),
    ("GB/T 99999-2026", "工业温室气体核算和报告要求"),
    ("GB 17167-2025", "用能单位能源计量器具配备和管理通则"),
    ("GB/T 99999-2026", "单位产品能源消耗限额编制通则"),
    ("DB64/T 999-2026", "测试产品单位产品能源消耗限额"),
    ("Q/XYZ 999-2026", "测试产品单位产品能源消耗限额"),
    ("JC 9999-2026", "测试产品单位产品能源消耗限额"),
    ("GB 99999-2026其他", "测试产品单位产品能源消耗限额"),
])
def test_out_of_scope_classification_uses_title_and_national_number(number, title):
    standard = _load("gb-47835-2026").model_copy(update={
        "id": "alternate-id", "number": number, "title": title,
    })
    assert not is_in_product_scope(standard)
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        load_rules(standard)


@pytest.mark.parametrize(("identity", "number"), [
    ("gb-47835-2026", "GB/T 47835-2026"),
    ("gb-47835-2026", "ＧＢ／Ｔ 47835—2026"),
    ("gb-47835-2026", "GB 47835-2025"),
    ("gb-99999-2026", "GB 99999-2026"),
    ("gb-99999-2026", "GB/T 99999-2026"),
])
def test_only_catalogued_mandatory_versions_are_independent_targets(identity, number):
    from uebench.application.product_scope import is_trial_identity_in_product_scope

    standard = _load("gb-47835-2026").model_copy(update={"id": identity, "number": number})
    assert not is_in_product_scope(standard)
    assert not is_trial_identity_in_product_scope(identity, number, standard.title, legacy_title=True)
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        load_rules(standard)


@pytest.fixture
def scope_context(tmp_path):
    context = create_isolated_context(tmp_path / "appdata")
    try:
        context.standards.install(_load(LEGACY_ID))
        context.standards.install(_load("gb-47835-2026"))
        yield context
    finally:
        context.database.dispose()


def _request_for(standard):
    return EvaluationRequest(
        standard_id=standard.id,
        evaluation_date=standard.effective_date,
        product_id=standard.products[0].id,
        input_mode=InputMode.DIRECT,
        inputs={},
    )


def test_application_rejects_legacy_equipment_previews_and_guards_definitions(scope_context, monkeypatch):
    application = scope_context.application
    equipment = scope_context.standards.get_published(LEGACY_ID)
    request = _request_for(equipment)
    assert is_in_product_scope(_load("gb-29446-2019"))
    assert application.get_standard("gb-47835-2026") is not None
    assert application.get_standard(LEGACY_ID) is application.get_published_standard(LEGACY_ID) is None
    assert application.find_standard_source(LEGACY_ID) is None
    assert all(item.id != LEGACY_ID for item in application.list_current_standards(request.evaluation_date))
    for mode in StandardSelectionMode:
        assert application.get_standard_for_evaluation(LEGACY_ID, request.evaluation_date, mode) is None
        assert all(item.id != LEGACY_ID for item in application.list_standards_for_selection(request.evaluation_date, mode))
        with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
            application.preview_evaluation(request.model_copy(update={"selection_mode": mode}))
    monkeypatch.setattr(
        evaluation_support, "SUPPORTED_EVALUATION_STANDARD_IDS",
        evaluation_support.SUPPORTED_EVALUATION_STANDARD_IDS | {LEGACY_ID},
    )
    with pytest.raises(ValueError, match="不能用该标准"):
        application.evaluate(request)
    assert application.count_evaluations() == 0


def test_catalogue_and_installed_alternative_ids_are_filtered(scope_context, tmp_path):
    borrowed = _load("gb-47835-2026")
    # 模拟旧仓储及外部补充目录中出现另一国标号的设备能效和碳排放定义。
    equipment = borrowed.model_copy(update={
        "id": "gb-99998-2026", "number": "GB 99998-2026", "title": "光伏逆变器能效限定值及能效等级",
    })
    carbon = borrowed.model_copy(update={
        "id": "gb-99999-2026", "number": "GB 99999-2026", "title": "单位产品能源消耗限额与碳排放限额",
    })
    scope_context.standards.install(equipment)
    directory = tmp_path / "catalogue"
    directory.mkdir()
    (directory / "carbon.json").write_text(carbon.model_dump_json(), encoding="utf-8")
    application = ApplicationFacade(
        standards=scope_context.standards,
        evaluations=scope_context.evaluations,
        evaluation_service=scope_context.evaluation_service,
        catalogue_dir=directory,
    )
    assert {item.id for item in application.list_library_standards()} == {borrowed.id}
    assert application.get_standard(equipment.id) is application.get_standard(carbon.id) is None
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        application.preview_evaluation(_request_for(equipment))
    assert application.count_evaluations() == 0


def test_excel_rejects_new_and_previously_validated_equipment_inputs(scope_context, tmp_path):
    application = scope_context.application
    equipment = scope_context.standards.get_published(LEGACY_ID)
    request = _request_for(equipment)
    destination = tmp_path / "excluded.xlsx"
    with pytest.raises(LookupError, match="未找到已发布标准"):
        application.create_template(destination, LEGACY_ID)
    assert not destination.exists()
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        scope_context.template_service.create_template(destination, equipment)

    path = application.create_template(tmp_path / "generic.xlsx")
    workbook = load_workbook(path)
    sheet = workbook["评价信息"]
    sheet["B3"] = request.evaluation_date
    sheet["B4"] = request.standard_id
    sheet["B5"] = request.product_id
    workbook.save(path)
    workbook.close()
    result = application.validate_workbook(path)
    assert not result.valid
    assert any(issue.cell == "B4" and issue.message == OUTSIDE_SCOPE_MESSAGE for issue in result.issues)

    batch_id = "old-valid-batch"
    with scope_context.database.session() as session:
        session.add(ImportBatchRow(
            import_id=batch_id, source_file="old.xlsx", source_sha256="0" * 64,
            status=STATUS_VALIDATED, payload_json=request.model_dump_json(), validation_json="{}",
        ))
    with pytest.raises(ValueError, match="不属于单位产品能耗限额"):
        application.commit_workbook(batch_id)
    with scope_context.database.session() as session:
        assert session.get(ImportBatchRow, batch_id).status == STATUS_VALIDATED
    assert application.count_evaluations() == 0
