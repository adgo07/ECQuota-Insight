from datetime import date
from decimal import Decimal

from uebench.domain.models import (
    ComparisonDirection,
    Expression,
    IndicatorDefinition,
    InputDefinition,
    InputMode,
    ProductDefinition,
    PublicationStatus,
    SourceReference,
    StandardDefinition,
    ThresholdSet,
)


SOURCE = SourceReference(
    standard_number="GB 00000-2026",
    source_file="GB 00000-2026.pdf",
    source_sha256="a" * 64,
    page=5,
    table="表1",
)


def constant(value: str) -> Expression:
    return Expression(op="constant", value=value)


def make_standard(
    *,
    comparison: ComparisonDirection = ComparisonDirection.LTE,
    standard_id: str | None = None,
    standard_number: str | None = None,
) -> StandardDefinition:
    """一个最小可用标准定义。

    ``standard_id`` / ``standard_number`` 默认沿用测试占位标准（``gb-00000-2026``）。
    需要落在正式评价范围内的场景（例如 ``gb-29446-2019``）可以显式覆盖：此时
    id、number 与原文文件名三者保持一致，定义内部引用仍然自洽。
    """
    number = standard_number or SOURCE.standard_number
    identifier = standard_id or "gb-00000-2026"
    # 标准版本年份必须与标准编号末段一致（``StandardDefinition`` 自身会校验）。
    version = number.rsplit("-", 1)[-1]
    source = SOURCE.model_copy(update={"standard_number": number})
    indicator = IndicatorDefinition(
        id="energy",
        name="单位产品能耗",
        unit="kgce/t",
        comparison=comparison,
        direct_input_key="actual",
        input_definitions=[
            InputDefinition(key="actual", label="实际值", unit="kgce/t", modes=[InputMode.DIRECT])
        ],
        detail_formula=Expression(
            op="per_unit",
            args=[Expression(op="input", input_key="total"), Expression(op="input", input_key="production")],
        ),
        thresholds=ThresholdSet(level_1=constant("10"), level_2=constant("20"), level_3=constant("30")),
        source_references=[source],
    )
    product = ProductDefinition(
        id="product",
        name="测试产品",
        input_definitions=[
            InputDefinition(key="total", label="总能耗", unit="kgce", modes=[InputMode.DETAIL]),
            InputDefinition(
                key="production",
                label="产量",
                unit="t",
                minimum=Decimal("0"),
                modes=[InputMode.DETAIL],
            ),
        ],
        indicators=[indicator],
    )
    return StandardDefinition(
        id=identifier,
        number=number,
        title="选煤电力消耗限额" if number.startswith("GB 29446-") else "测试产品单位产品能源消耗限额",
        version=version,
        publication_status=PublicationStatus.PUBLISHED,
        publication_date=date(2026, 1, 1),
        effective_date=date(2026, 2, 1),
        source_file=source.source_file,
        source_sha256=SOURCE.source_sha256,
        products=[product],
    )
