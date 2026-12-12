# 2026-12-12 管理人员使用与计算复核

## 平台 / Contract 预检查

业务基线为 ECQuota-Insight 的 main，a822d581734246b30f2e22e7b8d7ef9fa78fc41f。GitHub 默认分支与本地 main 一致。按本仓 platform-lock.json 锁定 Qingzhou-contracts ee5feb0cc34dbd99790500fadd0c4c932e202a20 的 Architecture 2.1、Numeric Contract、Profiles 和 Conformance Vector v1。按中央 829853a943c421e0b9864d84f3d94970d2ddf688 的 GUIDE_INDEX 核对家族规格、UI 指南 v0.2、验收清单及交付规则。

- 必须保留离线应用层边界，使用 ECQUOTA_DECIMAL_FULL_VALUE_V1，Decimal、28 位、ROUND_HALF_EVEN，全值判定。禁止隐式预修约、默认容差、显示值回流和把 XLSX 浮点恢复为正式真值。
- LOCAL DEFECT 涉及同一净供电量在换算后丢失尾数，以及关联输入错误可能绕过一致性校验。仅精确移动单位量级，不增加业务修约。D-ECQ-006 仍为 REGISTERED DEVIATION，保留正式数值文本入口。无需修改中央 Contract。
- 相关标准已有 ECQ-STD-GB21258-001、ECQ-STD-GB45247-001。分别涉及空冷修正与插值范围，未改变这两项解释或其他标准解释。未改变正式评价范围、批准映射、签包、历史快照和冻结基线。

## 逐项覆盖

| 范围 | 检查办法与结果 |
|---|---|
| 桌面目录 | tests/test_industry_audit_contract.py 核对 65 个版本的入口、正式门禁和试算来源。正式评价限选煤、焦炭和水泥，水泥另有分线试算。 |
| 62 个试算版本 | tools/inspect_quota_trials.py 清点 1,193 组、1,263 行，全部有明细入口。[逐标准清单](指标试算输入与用例清单.md)列出每版工况和用例。4,684 条用例包含核表检查，不能等同于 4,684 次独立端到端评价。980 行有逐项 JSON，余下 283 行分属 GB 21351（259）、GB 21370（5）、GB 25324（19），由 tests/test_detail_metals_boundaries.py 按行核对。 |
| 算法 | 燃煤、燃气供热机组核对净供电量，包括零值、超过 28 位的单位换算和供热分项错误。试算行为升至 industry-benchmark-full-value-v3。旧快照保留原版本，重新试算才应用新检查。基础量和追溯说明共享一次求值。 |
| 管理人员操作 | 标准库粘贴全角编号、分词搜索、滚轮误选防护、隐藏工艺和未保存输入保护。台账按年度、类型和等级筛选，清除条件、空状态和分项计数可核对。历史摘要按保存值显示，4.50000000072 不再缩为 4.50。 |
| Excel | 回读生成的模板、结果和台账压缩包，核对单位、下拉、文本精度、筛选范围、公式样文本和错误值。正式导入仍暂缓。未在 Excel 或 WPS 中实开。 |
| 结构 | 检查分层依赖，合并试算文件打开及退出保护，去掉失效的自动补全初始化，统一标准号检索、台账筛选和换算。没有引入数据库迁移或网络服务。 |

## Android 与 iOS 预留入口

离线客户端从本地已校验的 LedgerRow 构造 LedgerEntry.index(row)，同一批摘要复用索引。用 LedgerQuery.model_validate_json 解析例如 `{"query":"3级","kind":"试算记录","year":2025}`，调用 ledger_page(entries, criteria, offset=0, limit=20)。每页 1 至 100 条，year 省略为全部，0 表示年度不明。返回 total、offset、items，保留类型和本地记录标识，不带磁盘路径、原始输入或规则快照。含企业名称的摘要仍须按企业资料保护。年度以统计期为准。等级只检索摘要明确列出的等级，不从首项推断整家企业合规。

接口限于本仓内部，尚未冻结为公共协议。tests/conformance/offline 在禁用 Qt、数据库、Office 库及联网的独立进程中执行台账查询、三项正式计算向量与 62 版明细样例。尚未交付移动客户端或验证真机存储、重开与交互。

## 验收证据与边界

Excel 及数值专项 221 项、界面与历史重开专项 22 项、明细边界专项 389 项、离线与应用层等组合回归 102 项分别通过。各组存在交集。完整回归和 Numeric 工作流以本次 PR 对应提交的检查记录为准。覆盖依据是现有映射、测试、保存记录和合成企业数据，未重新逐页审订全部标准原文。未构建或发布新安装包。
