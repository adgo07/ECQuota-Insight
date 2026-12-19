import json

import pytest

from check_delivery import check_delivery


QUOTE_REPLACE = """.replace('"', '""')"""


def transcript(expression, *, complete=False, finish_reason="length", tokens=128):
    content = json.dumps({"replacement": expression})
    return {
        "request": {"max_tokens": 128},
        "response": {
            "choices": [{
                "finish_reason": finish_reason,
                "message": {"content": content if complete else content[:-2]},
            }],
            "usage": {"completion_tokens": tokens},
        },
    }


def test_repeated_identical_calls_at_limit_in_unclosed_replacement():
    expression = "csv.reader(io.StringIO(text" + QUOTE_REPLACE * 12 + ".replace"
    result = check_delivery(transcript(expression))
    assert result["at_token_limit"] is True
    assert result["json_error"] == "Unterminated string starting at"
    assert result["trailing_identical_replace_calls"] == 12
    assert result["repeated_replacement_truncation"] is True


def test_complete_json_with_normal_replace_expression_is_not_flagged():
    expression = "csv.reader(io.StringIO(text.replace('a', 'b')), delimiter=delimiter)"
    result = check_delivery(transcript(expression, complete=True))
    assert result["at_token_limit"] is True
    assert result["json_error"] is None
    assert result["repeated_replacement_truncation"] is False


@pytest.mark.parametrize(
    ("expression", "metadata"),
    [
        ("text.replace('a', 'b').replace('b', 'c').replace('c', 'd').replace", {}),
        ("text" + QUOTE_REPLACE * 4, {"finish_reason": "stop"}),
        ("text" + QUOTE_REPLACE * 4, {"tokens": 127}),
    ],
)
def test_unclosed_json_needs_both_repetition_and_matching_budget_evidence(expression, metadata):
    result = check_delivery(transcript(expression, **metadata))
    assert result["json_error"] == "Unterminated string starting at"
    assert result["repeated_replacement_truncation"] is False
