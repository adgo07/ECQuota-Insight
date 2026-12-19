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

## 使用软件

- [安装与快速开始](docs/安装与快速开始.md)提供启动、升级、卸载与数据位置说明。
- [用户手册](docs/用户手册.md)提供批量对标、单家正式评价、试算、导出和换机步骤。安装版的“文档”目录提供两份用户说明。

## 当前开发源码

- 开发、构建和维护验收见[仓库使用说明](docs/仓库使用说明.md)。
- 以执行时实际 `main` SHA 为准；不要凭文档记忆 SHA。
- 62 个版本均可录入已核定指标值。可直接使用的明细、单位、折标或分摊小计及工况条件按标准区分，见[指标试算输入与用例清单](docs/governance/指标试算输入与用例清单.md)。
- 源码以 Git 精确提交或发布标签为准。`scripts/build_candidate.ps1` 是正式候选的构建入口，包含严格全量测试和工件检查。普通 PR 运行源码检查。
- 标准库随完整软件版本配套更新。批量对标工作台支持 XLSX、CSV 和粘贴名单，部分业务列可从文件预填。按标准整表导入并生成正式评价的流程暂缓开放。
- **RS05 当前阶段为 Product Simplification & Standard Library Pairing（IN PROGRESS）；不把旧 EXE / 安装包冒充为当前源码 Candidate，也不据此发布 0.2.0。**
- 候选构建内容见[候选交付清单](docs/交付清单-0.2.0.md)，历史执行证据见[RS05 执行报告](docs/governance/RS05_EXECUTION_REPORT.md)。

### 上一正式发布物 / Previous Release

- `UEBench 0.1.0`
- standard package `2026.09-published.2`

> 这是历史已发布版本，**不代表当前 main 源码**。其构建时间早于当前 GB 29446 与 Numeric v1 源码变更，因此不能用于验证当前源码行为。
> 历史资产与哈希见[0.1.0 交付清单](docs/history/legacy/交付清单.md)、[0.1.0 安装发布说明](docs/history/legacy/安装发布说明.md)和[历史验收台账](docs/验收记录.md)。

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

开发任务按[执行治理](AGENTS.md)查阅相关资料。做治理核对时，可运行 `python tools/repository_preflight.py`，先检查当前 Git 工作树身份。验证后可手动运行 `git fetch origin` 和 `git ls-remote --symref origin HEAD`，再用预检查查看本地 `main` 与已取得的 `origin/main` 的差异。

如需读取中央冻结文件，运行 `python tools/repository_preflight.py --central <已取得锁定提交的中央工作树>`，核对该中央工作树的 origin 和锁定提交中的冻结文件。预检查离线运行。
