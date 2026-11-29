# GB 16780—2021 水泥 Stage D 验收记录

记录日期 2026-11-29。验收对象为 Windows 候选源码 `d10196864098f913dbd76069578a0f9cc7d9d15c` 和配套签名包 `2026.11-published.3`。水泥试算与正式评价均使用冻结映射 V1.2 对应的 r3 规则。本文记录源码、签包及历史兼容证据。Windows 成品、原生 Word 和全量验收结果在末节登记。

## 平台与 Contract 预检查

| 项目 | 核对结果 |
|---|---|
| 业务仓、候选身份 | `origin` 为 `adgo07/ECQuota-Insight`。任务基线为 `08a9b89a92bb85e4a53abb333f8710cbd89bca16`，远程指南采用中央仓当前合并提交 `829853a943c421e0b9864d84f3d94970d2ddf688`。候选验收绑定完整源码 SHA `d10196864098f913dbd76069578a0f9cc7d9d15c`。 |
| 适用 Frozen 基线 | Architecture 2.1、Numeric Contract v1、Numeric Profiles v1 和 Numeric Conformance Vector v1。中央锁定 SHA 为 `ee5feb0cc34dbd99790500fadd0c4c932e202a20`。见 [platform-lock.json](../../platform-lock.json)。 |
| MUST | 正式值采用 `ECQUOTA_DECIMAL_FULL_VALUE_V1`，计算工作精度 28 位、`ROUND_HALF_EVEN`，按全值比较。界面、快照与报告可追溯至适用规则修订、计算器和数值配置。历史报告读取原请求、结果与规则快照。 |
| MUST NOT | 禁止隐式比较修约、显示值参与判级和运行环境 Decimal context 改变正式结果。Excel 正式入口不得接纳已物化成 Python `float` 的权威数值。规则升级不得触发历史结果重算。 |
| 冲突与治理 | 旧 r1 实现与已批准水泥映射的差异按本地实现缺陷（`LOCAL DEFECT`）跟踪。r3 接入采用既有决定。已登记平台偏差仍由锁定文件管理。无需修改中央 Contract。 |
| Standard Issue 与软件解释 | 涉及 `ECQ-STD-GB16780-001` 与 `ECQ-STD-GB16780-003`。沿用部分外购熟料使用综合煤耗 `e_sh` 以及先海拔后配比修正的批准解释。熟料配比只由熟料消耗和水泥产量自动计算，沿用 2026-11-12 Owner 决定。此次正式接入未改变这些解释。见 [冻结映射 V1.2](../../standards/mappings/GB16780-2021/标准映射表_V1.2_修订稿.md)、[配比输入决定](GB16780_CLINKER_RATIO_20261112.md)和[问题台账](../../STANDARD_ISSUES_REGISTER.md)。 |

## 配套签包与兼容

- `2026.11-published.3` 的包 ID 为 `gb16780-r3-from-2026.11-published.2`，SHA-256 为 `c107abe16e230e57829f897858ec4fcab6dd5a3c7595359fd11f9614d76f1745`。包内有 47 项标准、744 条规则及 0 个原文成员，使用现行产品 Ed25519 公钥验签。水泥 r3 的规范化规则快照 SHA-256 为 `5c1c6a879cabc2ad7da64924dc564f084ff86ead8128ad08db31c2e25b98598c`。[配套 PIN](../../release/standard-packages/PIN.json) · [验签及包差异测试](../../tests/test_standard_package_revision.py)
- 与归档父包 `2026.11-published.1` 比较，移除 GB 47834—2026 设备能效定义及水泥 r1 定义，再加入水泥 r3。其余 46 份标准定义及更正清单逐字节一致。旧签包原字节用于定向升级回归。[父包测试件](../../tests/fixtures/standard-packages/2026.11-published.1.uebench) · [包差异测试](../../tests/test_standard_package_revision.py)
- 签包对账定向覆盖空库安装和已有 `.1` 的数据库升级。升级生成备份，产品目录不再暴露设备能效。旧库中已写入的历史定义及水泥 r1 记录保留，后者的请求、结果、规则快照和规则哈希保持原值。PR #36 的旧 r2 快照也有独立读取及历史报告回归。[空库与升级用例](../../tests/test_standard_package_revision.py) · [旧 r2 快照回归](../../tests/test_cement_history.py)

## 签包驱动的源码桌面用例

在 Windows 上使用离屏 Qt 启动签包对账后的正常主窗口。合成工厂包含三条生产线。分线试算返回 15 个指标，当前数据库仍为空。正式入口点击计算后只保存一条记录，三条线共 15 个结果逐项匹配试算的数值与等级。保存记录绑定同一份 r3 规则快照，分项结果各自判级。

| 水泥综合能耗用例 | 精确结果（kgce/t） | 等级 |
|---|---:|---|
| 部分外购熟料原始明细，覆盖 `e_sh` 与 `E_sh` 的区分 | 93.32515 | 3 级 |
| 海拔和配比双修正正好达到 3 级限额，`K=1.0102`，自动配比为 80% | 100.9588 | 3 级 |
| 相同双修正条件，实际值超限 `0.0000001` | 100.9588001 | 未达 3 级 |

首次 Word 通过桌面结果按钮导出。独立 Python 进程重启后，禁用计算入口及当前规则仓查询，再从原记录导出 Word。两份 Word 的段落及表格正文一致，重启导出前后三件保存 JSON 逐字节一致。此项覆盖 DOCX 内容与持久化，原生 Word 实排另行登记。[签名包端到端用例](../../tests/test_gb16780_stage_d_signed.py) · [独立手算与 Golden](../golden/GB16780_GOLDEN_CANDIDATES_V1.md)

候选源码定向共 36 项通过。其中签包驱动桌面用例、签包工具、水泥历史和离线回放合计 32 项，生产公钥验签、父子包差异、空库安装和旧库升级另行运行 4 项。

## 独立离线计算

独立 Python 进程阻止 Qt、SQLite、SQLAlchemy、Word、Excel 及网络连接。水泥 r3 向量以表 3 粉磨线 29,000 kWh 和 1,000 t 为输入，得到 29 kWh/t、2 级，并核对原文哈希、规则修订、计算器版本和 Numeric Profile。同一过程重放选煤、焦炭向量及 62 个指标试算版本的边界用例。此项验证计算层依赖边界，Windows 成品在断网状态的保存和重开另行登记。[离线回放](../../tests/conformance/offline/test_offline_calculations.py) · [业务向量](../../tests/conformance/offline/desktop_cases.json)

## Windows 候选成品与全量验收

首个候选 d101968 从干净检出构建，冻结可执行程序 6 项自检与成品门禁 63 项通过。使用便携 ZIP，在 Windows 桌面逐项录入上述三条线，保存一条正式评价；重启后重开并导出 Word。Microsoft Word 12.0 原生打印布局得到六页，第 2 页末第二条线的结果表仅余表头。另发现交付清单和安装说明仍描述上一签包与设备能效目录。两项均属本仓交付缺陷。

修订版将水泥表头与首条数据行一同分页，并修正随包说明。成品门禁新增对交付文档与实际签包的一致性核验。旧首批规则回归中，水泥 r3 改用标准要求的明细输入与独立手算值。精确修订提交、最终成品哈希、原生 Word 复排和严格全量的验收结论在[本次交付 PR #47](https://github.com/adgo07/ECQuota-Insight/pull/47)登记。候选成品作为验收件，公开发行另行管理。

### 修订版成品结果

修订版源码为 `a215f285fda051ea4fa563a9bd0e84a51bbc710c`。Windows 冻结程序通过 6 项自检，64 项成品门禁全部通过，10 个交付件的 SHA-256 与清单一致。

| 工件 | SHA-256 |
|---|---|
| 便携 ZIP | `aea8a43e83b52a23290c5febe02367bc23bc5b208bab1cc930ed99e50b29f602` |
| 安装器 | `0477c2736d0559a8f5154c4ed0996b07f355924834b5eef155f99c18999f0a09` |
| 冻结 EXE | `0863a3cafe5d1fa57a6411e0a206dd74a6d6f3f26fc29b1c50c1445dfe3e9ae1` |

最终便携程序从同一条正式水泥历史记录重新导出 Word。Microsoft Word 12.0 打印布局实排 6 页、7 表，全部表头与第一条数据同页，原孤立表头和首行均位于第 3 页。逐段对照，440 段正文与修订前一致。3 条保存记录的请求、结果和规则快照逐字节一致。Windows 桌面还实际保存与重开选煤 5 kW·h/t、焦炭 111 kgce/t 的 1 级样例。从旧 48 项标准库升级可见备份，保留旧焦炭快照。新装仅写入新版签包的 47 项标准，现行签包不含设备能效定义。

### 安装升级及 Stage D 结论

以 `df816933f8b7511903668c0f514d5269c87a5bb7` 在独立 Windows runner 重建历史 0.1.0 安装器，安装后写入旧选煤记录，再覆盖安装当前候选。升级启动、重开、同版重装、卸载保留数据均通过。安装后的程序和标准包与同次构建清单哈希相符，旧记录内容一致。本次升级按不同版本的实际主窗标题识别启动完成。该次构建与上述 Word 便携件的生产代码、数据和打包配置相同。[安装升级实测](https://github.com/adgo07/ECQuota-Insight/actions/runs/46265125544)

**GB 16780—2021 水泥 r3 的 Windows 桌面 Stage D 业务验收通过，状态为 SUPPORTED。** 正式入口覆盖冻结映射约定的逐线、逐指标核算和留档。严格全量回归与合并状态可在 [PR #47](https://github.com/adgo07/ECQuota-Insight/pull/47) 的当前提交查证。
