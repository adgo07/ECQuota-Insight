import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
STABLE_DOCUMENTS = [ROOT / name for name in ("TASK_STATE.md", "HANDOFF.md", "参考标准开发路线.md")]


def test_user_facing_documents_have_no_hidden_control_characters() -> None:
    documents = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")), *STABLE_DOCUMENTS]
    assert documents
    for path in documents:
        content = path.read_text(encoding="utf-8")
        assert not any(char in content for char in ("\t", "\x00", "\x0b", "\x0c")), path
    for path in STABLE_DOCUMENTS:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert line == line.rstrip(), (path, number)


_STATE = r"DONE|NOT STARTED|PARTIAL|BLOCKED|IN PROGRESS(?: / RELEASE CANDIDATE)?"


def _current_state(content: str) -> str:
    _, heading, remaining = content.partition("\n## 当前状态\n")
    assert heading
    return remaining.split("\n## ", 1)[0]


def test_three_stable_documents_have_consistent_current_states() -> None:
    current = {
        path.name: _current_state(path.read_text(encoding="utf-8"))
        for path in STABLE_DOCUMENTS
    }
    scope = json.loads((ROOT / "data/delivery-scope.json").read_text(encoding="utf-8"))
    pin = json.loads((ROOT / "release/standard-packages/PIN.json").read_text(encoding="utf-8"))
    expected_stages = {"ECQ-GOV01", *(f"RS0{i}" for i in range(1, 7))}
    states = {}
    for name, section in current.items():
        rows = re.findall(rf"^\| (ECQ-GOV01|RS0[1-6]) \| `({_STATE})` \|$", section, re.M)
        assert len(rows) == len(expected_stages), (name, rows)
        states[name] = dict(rows)
        assert set(states[name]) == expected_stages, (name, states[name])

        formal_row = next(line for line in section.splitlines() if line.startswith("| 正式评价 |"))
        standard_ids = {f"gb-{number}-{year}" for number, year in re.findall(r"GB (\d+)—(\d{4})", formal_row)}
        assert standard_ids == set(scope["formal_evaluation_standard_ids"]), name
        pin_row = next(line for line in section.splitlines() if line.startswith("| 配套签名包 |"))
        assert pin["data_version"] in pin_row, name
        assert f"{pin['standard_count']} 项标准、{pin['rule_count']} 条规则" in pin_row, name

    assert all(stages == states["TASK_STATE.md"] for stages in states.values()), states


# ---------------------------------------------------------------------------
# ECQ-RS05 M2 §四/§五：文档必须与**当前**产品一致，而不是停留在旧交付物
# ---------------------------------------------------------------------------


def test_user_manual_matches_the_current_product() -> None:
    """用户手册不得再描述 Excel 用户页面、标准包安装或“系统维护”页。"""

    manual = (ROOT / "docs" / "用户手册.md").read_text(encoding="utf-8")
    assert "无需单独安装" in manual, "用户手册必须说明普通用户无需安装标准包"
    assert "系统维护" not in manual, "用户手册必须使用“设置”，不得再写“系统维护”"
    assert "全国标准信息公共服务平台" in manual, "标准原文必须走已登记的官方网页"
    assert "Excel Adapter" in manual and "暂缓" in manual, (
        "Excel 必须写明技术能力保留、正式用户流程暂缓"
    )
    assert "「Excel导入」页面提供固定模板" not in manual, "不得再把 Excel 导入描述为用户页面"
    assert "本候选版提供 GB 29446—2019 选煤、GB 21342—2025 焦炭和 GB 16780—2021 水泥的正式对标入口" in manual


def test_repository_guide_describes_the_current_test_and_build_model() -> None:
    """开发说明不得再要求手工装标准包、包内 PDF 或旧版 ZIP。"""

    guide = (ROOT / "docs" / "仓库使用说明.md").read_text(encoding="utf-8")
    assert "不需要手工安装任何标准包" in guide
    assert "UEBench-0.1.0-win-x64.zip" not in guide, "不得再把本机旧 ZIP 当作测试前提"
    assert "build_candidate.ps1" in guide, "必须写明唯一正式 Candidate 构建入口"
    assert "Git exact commit / release tag" in guide, "必须写明源码权威是 Git 提交/标签"


def test_agents_has_exactly_one_minimum_reading_order() -> None:
    """AGENTS.md 只保留一套“开工前读取顺序”（M2 §六）。"""

    content = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert content.count("### 4.1 统一读取顺序") == 1
    assert "### 4.1 当前权威读取顺序" not in content, "旧的第二套读取顺序必须已合并"
    assert "8. 中央 docs/GUIDE_INDEX.md" in content
    assert "### 4.2 正式报告必须写平台 / Contract 预检查" in content
