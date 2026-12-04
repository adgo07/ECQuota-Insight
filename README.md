# 单位产品能耗限额评价软件（ECQuota / `uebench`）

仓库：<https://github.com/adgo07/ECQuota-Insight>（Module ID `qz.energy_quota`）

## 当前产品目标

> Windows 候选版的 65 个单位产品能耗限额国标版本均有计算入口。选煤、焦炭和水泥提供正式评价，其他 62 个版本提供按指标试算。

本产品专用于中国国家标准规定的单位产品能耗限额。设备能效和碳排放核算、评价均在产品范围之外。

| 项目 | 值 |
|---|---|
| Reference Standard | `GB 29446—2019 选煤电力消耗限额` |
| 总体开发路线 | [`参考标准开发路线.md`](参考标准开发路线.md)（唯一路线入口） |
| 当前任务 | [`TASK_STATE.md`](TASK_STATE.md) |
| 当前交接 | [`HANDOFF.md`](HANDOFF.md) |
| 标准映射 | [映射总索引](standards/mappings/INDEX.md)、[目录与版本规范](standards/mappings/README.md) |
| 治理基线 | [`PLATFORM_BASELINE.md`](PLATFORM_BASELINE.md)、[`platform-lock.json`](platform-lock.json) |

## 当前开发源码 / Current Development Source

- 以执行时实际 `main` SHA 为准；不要凭文档记忆 SHA。
- 62 个版本均可录入已核定指标值。可直接使用的明细、单位、折标或分摊小计及工况条件按标准区分，见[指标试算输入与用例清单](docs/governance/指标试算输入与用例清单.md)。
- **源码权威是 Git exact commit / release tag**；正式 Candidate 只有 `scripts/build_candidate.ps1` 一个构建入口（含严格全量测试与 Artifact Gate），普通 PR 不再触发完整候选构建。见 [仓库使用说明](docs/仓库使用说明.md)。
- 普通用户无需管理标准包；标准库随完整软件版本配套更新。Excel Adapter 技术能力保留，Excel 正式用户流程暂缓开放。
- **RS05 当前阶段为 Product Simplification & Standard Library Pairing（IN PROGRESS）；不把旧 EXE / 安装包冒充为当前源码 Candidate，也不据此发布 0.2.0。**
- 2026-10-27 [PR #33](https://github.com/adgo07/ECQuota-Insight/pull/33) 已按用户验收授权合并（`77665b87c9f1ff77c24d26fa5ffbd057c1d12cee`）：统一导航、选煤单页自动保存、历史只读分页详情、紧凑列表及官方地址请求反馈已进入 main。源码 UI 已有 Win11 原生 150% 证据；最终候选安装包、真实离线、125%／跨屏等仍待验证。当前操作见[用户手册](docs/用户手册.md)，证据与交付缺口见[RS05 执行报告](docs/governance/RS05_EXECUTION_REPORT.md)。UI 合并不等于产品发布。

### 上一正式发布物 / Previous Release

- `UEBench 0.1.0`
- standard package `2026.09-published.2`

> 这是历史已发布版本，**不代表当前 main 源码**。其构建时间早于当前 GB 29446 与 Numeric v1 源码变更，因此不能用于验证当前源码行为。
> 交付物清单与历史哈希见 [`docs/交付清单.md`](docs/交付清单.md)、[`docs/安装发布说明.md`](docs/安装发布说明.md) 与 [`docs/验收记录.md`](docs/验收记录.md)（历史验收台账）。

## 开发启动

在 Windows 双击 `start-main.cmd` 启动主线源码。运行 `.\start-main.cmd --check` 可执行启动预检并核对提交。启动器使用 `main` 工作树，并核对其提交与最近一次 `git fetch origin` 得到的 `origin/main` 一致。启动时可离线使用。

需要在其他开发分支调试时，在该分支的工作树运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m uebench.main
```

启动、测试与构建说明见 [仓库使用说明](docs/仓库使用说明.md)（**不需要**手工安装标准包、包内 PDF 或旧版 ZIP）。

## 当前 Numeric 规则

- 正式语义为 **Decimal full-value exact comparison**，不执行全局 ROUND6；显示精度不参与判级。
- 项目 Numeric Profile：`ECQUOTA_DECIMAL_FULL_VALUE_V1`。
- **历史口径（已废止）**：早期版本对等级边界两侧执行 `ROUND(value, 6)` + `ROUND_HALF_UP`。该无依据全局 ROUND6 已由 Numeric Contract v1 Full Adoption 移除（`D-ECQ-001` 已关闭）；仅在标准原文或正式 Rule 显式要求修约时才允许 explicit rounding。
- 当前权威来源：[`platform-lock.json`](platform-lock.json)（locked SHA）、[`docs/统一判定规范.md`](docs/统一判定规范.md)、[`docs/governance/NUMERIC_V1_ADOPTION_REPORT.md`](docs/governance/NUMERIC_V1_ADOPTION_REPORT.md)。

## 设计原则

所有标准后续开发和完善须遵循 [统一判定规范](docs/统一判定规范.md)。

- 标准原文及修改单优先于目录和汇编。
- 所有数值使用 `Decimal`，规则不执行任意 Python 代码。
- 每个指标单独判级，不生成总体等级。
- 已完成评价保存规则快照，标准更新不改写历史结果。
- 运行时不依赖原始资料盘符。

## 当前交付范围

- 桌面目录共 65 个单位产品能耗限额标准版本。选煤 GB 29446—2019、焦炭 GB 21342—2025、水泥 GB 16780—2021 提供正式评价。另有 62 个版本可按指标试算，水泥也可单独分线试算。两项补充旧版题录存放在 `src/uebench/resources/edition_catalogue/`。详见[当前任务](TASK_STATE.md)。
- `data/definitions/` 管理签包机器定义。已锁定的配套签包 `2026.11-published.3` 含 47 项标准、744 条规则。设备能效标准 GB 47834—2026 仅在归档旧包和旧库追溯数据中保留。`standards/development/scope-63` 和 `scope-65` 仅供历史追溯。
- 标准原文不随软件分发、也不保存在软件数据目录；普通界面通过已登记的官方网页查看。
- 普通用户不安装、不导入、不扫描也不维护标准包；标准规则确认表为 `LEGACY_REFERENCE_ONLY`，不作为发布正确性依据。

## 常用命令

- 历史规则确认表只读校验：`python tools/publish_confirmed_rules.py --help`；旧 `--apply` 写入口已退出，不作为现行发布方式。
- 隔离草案复核：`python tools/review_confirmed_rules.py --help`。
- 运行测试：`python -m pytest -q -p no:cacheprovider --basetemp <可写临时目录>`。

## 阅读顺序

1. `AGENTS.md`（执行治理）
2. `TASK_STATE.md`（当前任务）
3. `参考标准开发路线.md`（当前路线）
4. `STANDARD_ISSUES_REGISTER.md`（标准问题）
5. `platform-lock.json`（治理基线）
6. 当前任务直接相关的代码 / 测试

Numeric 任务再读 `docs/统一判定规范.md`。历史资料（`docs/history/`、`docs/audits/`、`docs/验收记录.md`）按需读取，**不属于默认必读**。
