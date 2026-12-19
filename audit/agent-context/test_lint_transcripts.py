import json
import sys

import pytest

from lint_transcripts import lint_transcript, main


SOURCE = "src/uebench/application/batch_inputs.py"
OTHER = "src/uebench/application/batch_roster.py"


def transcript(*turns):
    messages = [
        {"role": "system", "content": "You may read up to eight times."},
        {"role": "user", "content": "Repository instructions:\n原始说明\nTask:\n测试"},
    ]
    for request, output in turns:
        messages.extend((
            {"role": "assistant", "content": request if isinstance(request, str) else json.dumps(request)},
            {"role": "user", "content": f"Interface reply:\n{output}"},
        ))
    return {"messages": messages, "timings": [{"seconds": 1} for _ in turns]}


def edit(path, old, new="replacement"):
    return {"path": path, "old": old, "new": new}


def test_repeat_detection_uses_returned_lines_and_keeps_partial_progress():
    first = {"op": "read", "path": SOURCE, "line": 1, "lines": 2}
    overlap = {"op": "read", "path": SOURCE, "line": 2, "lines": 4}
    repeated = {"op": "read", "path": SOURCE, "line": 2, "lines": 8}
    findings = lint_transcript(transcript(
        (first, "zero\none"),
        (overlap, "one\ntwo"),
        (repeated, "one\ntwo"),  # 响应在文件末尾截短。
        ({**first, "path": OTHER}, "zero\none"),
        (first, "read budget reached"),
    ))
    assert [(finding.code, finding.turn, finding.path) for finding in findings] == [
        ("repeat-read", 3, SOURCE), ("repeat-read", 5, SOURCE),
    ]


def test_ungrounded_replacements_use_preceding_exact_source_for_same_path():
    findings = lint_transcript(transcript(
        ({"op": "list", "text": "batch_inputs"}, SOURCE),
        ({"op": "find", "text": "guess"}, f"{SOURCE}:14"),
        ({"op": "read", "path": SOURCE, "line": 14}, "unavailable"),
        ({"op": "read", "path": OTHER, "line": 14}, "exact code"),
        ({"op": "submit", "edits": [edit(SOURCE, "exact code"), edit(SOURCE, "unavailable")]},
         "old text must match exactly once"),
        ({"op": "read", "path": SOURCE, "line": 14}, "exact code"),
        ({"op": "submit", "edits": [edit(SOURCE, "exact code")]}, "accepted"),
    ))
    assert [(finding.code, finding.turn, finding.edit) for finding in findings] == [
        ("ungrounded-replacement", 5, 1), ("ungrounded-replacement", 5, 2),
    ]


def test_contiguous_reads_and_ordered_edits_are_supported():
    findings = lint_transcript(transcript(
        ({"op": "read", "path": SOURCE, "line": 2, "lines": 1}, "second"),
        ({"op": "read", "path": SOURCE, "lines": 1}, "first"),
        ({"op": "read", "path": SOURCE, "line": 4, "lines": 1}, "fourth"),
        ({"op": "submit", "edits": [
            edit(SOURCE, "first\nsecond", "known change"),
            edit(SOURCE, "known change", "final"),
            edit(SOURCE, "final\nfourth"),  # 第三行未回显，不能跨空洞拼接。
        ]}, "old text must match exactly once"),
        ({"op": "submit", "edits": [edit(SOURCE, "final")]}, "old text must match exactly once"),
    ))
    assert [(finding.turn, finding.edit) for finding in findings] == [(4, 3), (5, 1)]


def test_invalid_model_output_preserves_turn_numbers():
    findings = lint_transcript(transcript(
        ("{", "Expecting property name enclosed in double quotes"),
        ({"op": "submit", "edits": [edit(SOURCE, "guess")]}, "old text must match exactly once"),
    ))
    assert [(finding.turn, finding.edit) for finding in findings] == [(2, 1)]


def test_cli_reads_primary_transcripts_and_reports_findings(tmp_path, capsys, monkeypatch):
    path = tmp_path / "blind.transcript.json"
    path.write_text(json.dumps(transcript()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["lint_transcripts.py", str(path)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == [{"transcript": str(path), "findings": []}]

    path.write_text(json.dumps(transcript(
        ({"op": "submit", "edits": [edit(SOURCE, "unseen")]}, "old text must match exactly once"),
    )), encoding="utf-8")
    assert main() == 1
    finding = json.loads(capsys.readouterr().out)[0]["findings"][0]
    assert finding["code"] == "ungrounded-replacement"

    path.write_text(json.dumps({"prompt": "supplement format"}), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "messages" in capsys.readouterr().err
