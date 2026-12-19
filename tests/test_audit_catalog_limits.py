"""目录标准的独立表值抽查，不向产品开放评价。优先选择表1首个有明确量纲的产品。

旧版本的三个槽依次保存先进、准入、限定值，仅核对原文表值和对应人群的边界。
下表来自各标准原文，并未从仓库规则生成。每个编号的一行是最低限度的回归样本。
"""
from decimal import Decimal

import pytest

from tests.test_industry_audit_contract import definition
from tests.test_new_2026_rules import load as load_original_rule
from uebench.domain.engine import EvaluationEngine
from uebench.domain.grading import grade_value
from uebench.domain.models import EvaluationRequest, Grade, InputMode, InputValue, PublicationStatus


# 标准版本 | 原文工艺在库中的稳定标识 | 单位 | 独立表值 | 判定方向
VECTORS = """
21344-2023 gb_21344-2023-ammonia-anthracite kgce/t 1090,1100,1350 lte
21345-2024 electric-furnace-yellow-phosphorus kgce/t 2300,2450,2800 lte
29141-2024 sulfur-acid kgce/t -160,-150,-110 lte
29145-2023 tungsten-black kgce/t 550,1150,1450 lte
29435-2025 ion-01 tce/t 1.41,1.46,1.62 lte
29447-2026 polysilicon-trichlorosilane kgce/kg 5.0,5.5,6.3 lte
29450-2012 pool-e-fine kgce/t 750,750,900 legacy
30182-2013 friction-material-molded kgce/t 115,135,175 legacy
30185-2025 decorative-thermal kgce/10^4m2 2400,3000,4400 lte
30251-2024 gb_30251-2024-refinery kgoe/(t·能量因数) 6.85,7.50,8.50 lte
30530-2024 dimethylsiloxane kgce/t 650,750,1000 lte
31825-2024 gb_31825-2024-bleached-chemical-wood-self kgce/Adt 180,220,260 lte
31830-2024 tdi kgce/t 340,500,950 lte
32032-2024 mining-open-pit kgce/t 0.45,0.85,1.05 lte
32044-2015 sugarcane kgce/t 225,320,550 legacy
32047-2025 gb_32047-2025-beer kgce/kL 26,35,60 lte
32051-2024 titanium-dioxide-rutile kgce/t 860,1000,1300 lte
36889-2025 gb_36889-2025-polyester-polymerization kgce/t 85,90,100 lte
45246-2025 medium-density-fiberboard kgce/m3 118,130,180 lte
45549-2025 gb_45549-2025-flake-graphite kgce/t 125,155,215 lte
46029-2025 gb_46029-2025-silver-process kgce/t 680,700,740 lte
47834-2026 module-topcon % 24.0,23.7,23.2 gte
47835-2026 monocrystalline-silicon kgce/kg 1.90,2.16,2.58 lte
""".strip().splitlines()


@pytest.mark.parametrize("number,product_id,unit,limits,kind", [line.split() for line in VECTORS])
def test_reference_row_and_boundaries(number, product_id, unit, limits, kind):
    std = load_original_rule("GB 47834-2026") if number == "47834-2026" else definition(number)
    product = next(p for p in std.products if p.id == product_id)
    indicator = product.indicators[0]
    assert indicator.unit == unit
    assert indicator.comparison.value == ("gte" if kind == "gte" else "lte")
    baseline = tuple(map(Decimal, limits.split(",")))
    delta = Decimal("0.0000001") * (-1 if kind == "gte" else 1)
    source_limits = {f"LEVEL_{i}": value for i, value in enumerate(baseline, 1)}
    if number != "29141-2024":
        expressions = indicator.thresholds
        assert tuple(Decimal(v.value) for v in (expressions.level_1, expressions.level_2, expressions.level_3)) == baseline
    if kind == "legacy":
        # 表1现有企业只对限定值、表2新建只对准入值、表3先进对标只对先进值。
        for i, threshold in enumerate(baseline, 1):
            applicable = {f"LEVEL_{i}": threshold}
            assert grade_value(threshold, applicable, indicator.comparison) != Grade.NOT_QUALIFIED
            assert grade_value(threshold + delta, applicable, indicator.comparison) == Grade.NOT_QUALIFIED
        return
    for i, threshold in enumerate(baseline, 1):
        for actual, expected in [(threshold, Grade(f"LEVEL_{i}")),
                                 (threshold + delta, Grade(f"LEVEL_{i+1}") if i < 3 else Grade.NOT_QUALIFIED)]:
            if std.publication_status != PublicationStatus.PUBLISHED:
                assert grade_value(actual, source_limits, indicator.comparison) == expected
                continue
            inputs = {indicator.direct_input_key: InputValue(value=actual, unit=unit)}
            if number == "29141-2024":
                inputs.update({"acid.product_type": InputValue(value="浓硫酸"),
                               "sulfur.has_low_temperature_heat_recovery": InputValue(value=False)})
            req = EvaluationRequest(standard_id=std.id, product_id=product_id, input_mode=InputMode.DIRECT,
                                    evaluation_date=std.effective_date, inputs=inputs)
            evaluated = EvaluationEngine().evaluate(std, req).results[0]
            assert evaluated.corrected_thresholds == source_limits
            assert evaluated.grade == expected
