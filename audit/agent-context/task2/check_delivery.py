"""事后识别第二任务中重复替换调用耗尽生成预算的未闭合响应。"""

import argparse
import io
import json
from pathlib import Path
import re
import token
import tokenize


REPLACEMENT_START = re.compile(r'\A\s*\{\s*"replacement"\s*:\s*')
REPLACE_CALL = (".", "replace", "(")
CALL_WIDTH = 7
MIN_REPEATS = 3


def _unterminated_replacement(content, error):
    start = REPLACEMENT_START.match(content)
    if start is None or error.pos != start.end() or error.msg != "Unterminated string starting at":
        return ""
    try:
        # 只解码已收到的字符串前缀供诊断，不补全或应用工件。
        return json.loads(content[error.pos:] + '"')
    except json.JSONDecodeError:
        return ""


def _trailing_replace_repeats(replacement):
    tokens = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(replacement).readline):
            if item.type not in (token.NEWLINE, token.NL, token.ENDMARKER):
                tokens.append((item.type, item.string))
    except (tokenize.TokenError, IndentationError):
        # 截断的 Python 表达式仍可提供已完整接收的词元。
        pass

    for tail_size in range(min(len(tokens), CALL_WIDTH - 1) + 1):
        end = len(tokens) - tail_size
        call = tokens[max(0, end - CALL_WIDTH):end]
        if len(call) != CALL_WIDTH:
            break
        if (
            tuple(value for _, value in call[:3]) != REPLACE_CALL
            or call[3][0] != token.STRING
            or call[4] != (token.OP, ",")
            or call[5][0] != token.STRING
            or call[6] != (token.OP, ")")
            or tokens[end:] != call[:tail_size]
        ):
            continue
        count = 0
        while end >= CALL_WIDTH and tokens[end - CALL_WIDTH:end] == call:
            count += 1
            end -= CALL_WIDTH
        return count
    return 0


def check_delivery(transcript):
    """读取原始请求和响应，区分预算截断、JSON 解码及重复三项证据。"""
    request = transcript["request"]
    response = transcript["response"]
    choice = response["choices"][0]
    content = choice["message"]["content"]
    if not isinstance(content, str):
        raise ValueError("原始响应缺少文本 content")

    finish_reason = choice.get("finish_reason")
    max_tokens = request["max_tokens"]
    completion_tokens = response.get("usage", {}).get("completion_tokens")
    at_token_limit = (
        finish_reason == "length"
        and type(max_tokens) is int
        and type(completion_tokens) is int
        and 0 < max_tokens == completion_tokens
    )
    json_error = None
    repeats = 0
    try:
        json.loads(content)
    except json.JSONDecodeError as exc:
        json_error = exc.msg
        repeats = _trailing_replace_repeats(_unterminated_replacement(content, exc))
    return {
        "finish_reason": finish_reason,
        "max_tokens": max_tokens,
        "completion_tokens": completion_tokens,
        "at_token_limit": at_token_limit,
        "json_error": json_error,
        "trailing_identical_replace_calls": repeats,
        "repeated_replacement_truncation": at_token_limit and repeats >= MIN_REPEATS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcripts", nargs="+", type=Path, metavar="转录.json")
    args = parser.parse_args()
    samples = []
    for path in args.transcripts:
        try:
            sample = check_delivery(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            parser.exit(2, f"{path}: 缺少可核验的原始响应（{exc}）\n")
        samples.append({"transcript": path.name, **sample})
    print(json.dumps({"scope": "post_hoc_unscored", "samples": samples}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
