from types import SimpleNamespace

import pytest

from uebench.application.benchmark_display import threshold_gap


@pytest.mark.parametrize(("grade", "actual", "limits", "operator", "criterion", "expected"), [
    ("2级", "8180", ["8050", "8300", "8400"], "lte", None, "高于1级限值（8050 kW·h/t）130"),
    ("3级", "9", ["10", None, "8"], "gte", None, "低于1级限值（10 kW·h/t）1"),
    ("未达3级", "8401", ["8050", "8300", "8400"], "lte", None, "高于3级限值（8400 kW·h/t）1"),
    ("符合限定值", "5", [None, None, "5"], "lte", "限定值", "等于限定值"),
    ("1级", "3.00000001", ["5", "6", "7"], "lte", None, "约 "),
    ("暂不能判定", "—", ["1", "2", "3"], "lte", None, None),
    ("2级", "2", ["1", "2", "3"], None, None, None),
])
def test_snapshot_gap(grade, actual, limits, operator, criterion, expected):
    item = SimpleNamespace(grade=grade, actual=actual, limits=limits, comparison=operator,
                           criterion=criterion, unit="kWh/t")
    text = threshold_gap(item)
    if expected is None:
        assert text == ""
    else:
        assert expected in text


def test_all_four_grade_labels_have_distinct_foreground_and_background_colors():
    from uebench.application.benchmark_display import RESULT_FILL, RESULT_INK, result_tone
    tones = [result_tone(label) for label in ("1级", "2级", "3级", "未达3级")]
    assert len({RESULT_FILL[tone] for tone in tones}) == 4
    assert len({RESULT_INK[tone] for tone in tones}) == 4
    assert result_tone("超出3级") == result_tone("未达3级")
