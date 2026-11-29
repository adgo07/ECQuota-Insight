# AGENTS.md — ECQuota-Insight

本文件补充当前仓库的执行治理，不覆盖既有 `HANDOFF.md`、README、标准原文、用户已确认业务口径和其他有效项目结论。

## 1. 仓库身份

| 项目 | 值 |
|---|---|
| Module ID | `qz.energy_quota` |
| 产品名称 | 单位产品能耗限额评价软件（程序包名 `uebench`） |
| 当前 Reference Standard | `GB 29446—2019 选煤电力消耗限额` |
| 当前产品阶段 | 参考标准 `GB 29446—2019` 产品闭环；当前阶段状态见 `TASK_STATE.md` 与 `参考标准开发路线.md`（RS01–RS06） |
| 当前产品范围 | 中国国家标准规定的单位产品能耗限额。桌面目录覆盖 65 个标准版本。正式评价为 GB 29446—2019 和 GB 21342—2025，焦炭 SUPPORTED 依据见[验收记录](docs/governance/GB21342_STAGE_D_ACCEPTANCE_20261118.md) |
| 旧签包兼容 | 已锁定的 `2026.11-published.1` 保留 48 项标准、765 条规则的物理包身份。GB 47834—2026 只作历史兼容资料，后续新签包排除该项。`standards/development/scope-63` 与 `scope-65` 是开发范围的历史快照 |
| Canonical repository | `https://github.com/adgo07/ECQuota-Insight.git` |

本仓仍独立开发、独立安装、独立升级、独立离线运行。

设备能效标准和碳排放核算、碳排放评价均在本产品范围之外。生产标准库、试算和正式评价只接入国家标准规定的单位产品能耗限额。

### 1.1 仓库身份与本地执行环境

**仓库身份**以 GitHub owner/repository 与 `git origin` 为准，**不以本地文件夹名或绝对路径为准**：

| 仓库 | Canonical repository |
|---|---|
| 本仓（ECQuota-Insight） | `https://github.com/adgo07/ECQuota-Insight.git` |
| 中央治理仓（Qingzhou-contracts） | `https://github.com/adgo07/Qingzhou-contracts.git` |
| 兄弟业务仓 | `https://github.com/adgo07/EquipEffi.git`、`https://github.com/adgo07/GHGTOOL.git` |

规则：

1. 本仓长期身份以 GitHub owner/repository + `git origin` 为准；**本地绝对路径只是当前运行环境，不是仓库身份**；
2. **不得**把某台电脑的 `C:\` / `D:\` / `E:\` / `G:\` 等绝对路径当成跨机器固定路径；
3. 历史 HANDOFF / 报告中的绝对路径只是**历史执行环境记录**，不得直接作为当前 checkout 地址；
4. **不得仅凭文件夹名判断仓库**；本仓本地目录名与实际仓库名不一致是正常情况；
5. **不得假设** `Qingzhou-contracts` 一定位于 `../Qingzhou-contracts` 或任何固定相对位置。

**本地正式任务开始前必须实际确认**（不得凭记忆或上次会话推断）：

```powershell
git rev-parse --show-toplevel      # 实际工作树根
git remote get-url origin          # 实际 origin
git branch --show-current          # 当前分支
git rev-parse HEAD                 # 当前 head
git status --short                 # 工作区状态
git fetch origin                   # 同步远端
```

6. 必须确认当前 `origin` 与本任务指定的 GitHub 仓库**一致**；
7. **若 `origin` 不一致，必须 `BLOCKED` 停止，不得继续修改错误仓库**；
8. `fetch` 后检查默认分支 / `origin` 默认分支是否同步，并核对默认分支名（本仓默认分支为 `main`）；
9. 需要读取 `Qingzhou-contracts` 或其他青舟仓库时：
   - **已存在本地 clone**：先验证其 `origin` 指向预期 GitHub 仓库，再读取；
   - **没有可信本地 clone**：从 GitHub 读取；
   - 不得仅凭文件夹名判断仓库；
   - 不得假设中央仓位于任何固定相对路径。

## 2. 本仓专属硬规则

### 2.1 Numeric v1 正式执行规则

项目级 Numeric Profile：

`ECQUOTA_DECIMAL_FULL_VALUE_V1`

正式默认语义：

```text
representation      = Decimal
working_precision   = 28
working_rounding    = ROUND_HALF_EVEN
formal comparison   = full-value exact
implicit rounding   = forbidden
business tolerance  = none by default
display rounding    = presentation-only
```

公共 Engine **不得**恢复：

- 默认 ROUND6；
- 无来源的 pre-comparison quantize；
- global epsilon；
- display value 回流 formal comparison；
- caller ambient Decimal context 静默改变 authoritative result。

如果标准原文或正式 Rule 明确要求业务修约，必须显式声明：

- stage；
- places / precision / significant digits；
- rounding mode；
- purpose；
- source/provenance。

`Expression.round_places` 是**显式公式修约能力**（配合 `ExplicitRounding` 的 stage / mode / purpose / source），不是全局 ROUND6；不得把它当成隐式修约通道。

不得以“旧软件一直这样算”作为保留隐式修约的依据。

### 2.2 Numeric traceability 与 Conformance

新的正式计算结果至少必须能够识别：

- `numeric_contract_version`；
- `numeric_profile_id`；
- `calculator_version`；
- `rule_revision`；
- 必要时 `numeric_behavior_version`。

Numeric 相关修改至少运行：

- `tests/conformance/numeric/test_ecquota_numeric_v1.py`；
- 原 N01-A migration evidence；
- Numeric/domain/import tests；
- full suite；
- `.github/workflows/numeric-v1-adoption.yml`。

`tests/conformance/numeric/ecquota_numeric_v1_vectors.json` 必须继续符合中央 Frozen Conformance Vector v1 schema，并被真实执行，不能只生成 JSON。

### 2.3 Excel 数值入口特别规则

authoritative XLSX 数值如被 openpyxl 物化为 Python `float`，**必须拒绝**。

当前模板正式数值列要求以文本形式录入十进制 lexical value。不得再通过 `float -> str -> Decimal` 静默恢复为业务真值。

### 2.4 权威边界

- 标准原文、正式修改单和更具体法定/标准专属要求不得被通用公共 Contract 覆盖；
- Frozen Numeric Contract 规定默认 Numeric 语义；标准明确例外通过显式 Rule 表达；
- 普通业务问题、产品 Bug、单标准专属公式、专属 UI、产品内部实现继续在本仓解决；
- 公共 Contract 不得覆盖业务模块合法自治范围。

### 2.5 当前已知上位偏差

已关闭：

- `D-ECQ-001-global-round6-vs-frozen-full-value` — Numeric v1 Full Adoption 已移除公共 Engine 无依据默认 ROUND6。详见 `docs/governance/NUMERIC_V1_ADOPTION_REPORT.md`。

仍 OPEN（权威清单见 `platform-lock.json` 的 `known_deviations`）：

- `D-ECQ-002` Module/Capability Manifest 尚未正式实施；
- `D-ECQ-003` Workspace/Attempt/Record/Result 公共外围仅部分具备；
- `D-ECQ-004` 现有 `.uebench` 包不是正式 qzpack v1；
- `D-ECQ-005` Unit Contract 仍未正式采用；
- `D-ECQ-006` 中央 lossless XLSX numeric-cell 公共方案仍 OPEN。

### 2.6 禁止无关扩大范围

普通 Contract adoption / Numeric 任务不得借机默认要求：

- 重写业务 UI；
- 迁移数据库；
- 合并三个仓库；
- 启动 Suite / Mobile；
- 全量 qzpack 化；
- 为统一架构重写成熟业务能力。

只有与已冻结 Contract 直接冲突的生产行为，才允许做最小必要修复。

### 2.7 中文优先

在不破坏机器识别、稳定接口、Schema、API、代码标识符、自动化测试和跨平台兼容的前提下：

> 用户可见内容、治理文档、路线、执行报告、验收报告、PR/Issue 描述、错误/校验提示和面向人的说明优先使用中文。

稳定机器字段、JSON/YAML key、enum、API/schema field、Module ID、Contract ID、Python 类/函数/模块名等继续保持既有英文标识；面向人解释时优先使用“中文名称（英文标识）”。

### 2.8 本仓当前产品现实

- Windows Desktop 是当前第一交付平台；程序包名仍为 `uebench`；
- 普通页面不含企业属性、单一煤种工艺确认及合规主结论；
- GB 29446 现行批准映射的软件决定 D01 将有效比较后超过 3 级上限的结果命名为“未达3级”，现行源码页面与 Word 已同步；共同标签的适用边界见[统一判定规范 §10](docs/统一判定规范.md)。D02 要求该标准 $E_d>0$、$m>0$，明确属于软件防误录规则；
- 当前 Windows 候选、开发包及 Word 的构建身份与实测边界见[当前交接](HANDOFF.md)。选煤既往 Candidate 的证据见[交付补充验收记录](docs/governance/映射驱动单源规则与同源报告_V3_交付补充验收_20261018.md)。新版 Excel 工作簿交付仍暂缓。

### 2.9 新增与调整功能的产品规则（2026-11-25 用户确认）

以下规则适用于新功能、已有功能调整及相应验收。标准专属口径以标准原文及现行批准映射为准。

1. **判定职责与来源提醒。** 软件负责单位产品能耗限额判定。企业填报数据的来源、凭证、核实情况默认选填；缺失或未核实仅提示，不阻断计算、不改变等级。业务必需参数、单位、计算定义域和适用条件仍须校验。软件自动记录公式、系数和标准依据。
2. **先确认适用范围。** 区分“标准不适用”“信息不足，暂不能判定”和完成计算后的限额等级。适用信息不足时指出需要补充的条件；超限结论须有实际比较结果，名称沿用对应标准批准口径。
3. **共用物性与折标计算。** 按工况求普通水、蒸汽比焓统一采用 [IAPWS-IF97，R7-97(2012)](https://iapws.org/technical-guidance/release/IF97-Rev)，由本地公共计算模块离线求值，以 kJ/kg 传递。折标换算同样复用公共逻辑，由标准规则声明热量边界、折标基准、系数及取值优先级。已有有效比焓且标准允许时可直接录入。标准指定焓值、表值、方法或参考状态时按其依据取值，保留取值路径。例如焦炭批准映射中的附录表列系数直接取原值。
4. **求焓只收确定工况所需的量。** 干饱和蒸汽、饱和水各按饱和压力或饱和温度取对应相的焓；湿蒸汽另填干度（蒸汽质量分数） `x`，按 `h = (1 − x) × h_f + x × h_g` 计算，其中 `h_f`、`h_g` 分别为同一饱和状态下的液相、汽相比焓。仅知“饱和蒸汽”时须确认状态，除非标准已有明确约定。过热蒸汽和单相热水、凝结水按压力与温度求焓。区分表压和绝压；表压加项目采用的大气压后进入公式，大气压在项目内复用。校验相态、干度和公式适用范围；首次接入或调整算法时用官方校核点验证。
5. **一份评价共用一个结果。** 界面、Word 及其他输出读取同一正式结果或已保存的结果快照。按 §2.1 的全值规则判定，显示修约仅用于阅读。临界值显示后与限额相同时，应展示足以解释该结论的有效位数或比较说明。
6. **历史结果可复核。** 使用物性或折标计算时，随结果保存实际输入及单位、压力基准及用到的大气压、取值路径、比焓、折标系数和依据，以及实际使用的规则、算法与参数版本。历史展示与导出读取保存值；用户重新计算时记录新结果。
7. **界面少填，Word 简明。** 普通界面只要求填写影响适用性或计算的字段；可推导的值自动给出，可替代路径只展开所选路径的字段。Word 正文优先呈现评价对象与期间、适用标准、关键输入、计算结果、限额和结论。详细计算、取值来源和技术追溯按需展开或附后。

变更验收按实际触及的条目检查。例如调整数据录入时，用同一组有效参数分别填写和留空来源，核对等级一致；调整报告时，核对界面、导出与保存结果；升级物性算法时，同时核对官方校核点和既有历史记录。

## 3. 青舟中央治理入口

中央仓：

`https://github.com/adgo07/Qingzhou-contracts.git`

当前批准基线以本仓以下文件为准：

- `PLATFORM_BASELINE.md`
- `platform-lock.json`

**Frozen 权威文件**（Frozen Contract / Frozen Schema / Frozen Conformance / Architecture Frozen）：

> 按本仓 `platform-lock.json` 锁定的 commit SHA 读取。

**ACTIVE / ACTIVE-EVOLVING 指南**：

> 先读中央 `docs/GUIDE_INDEX.md`，按其路由读取中央仓当前正式合并的适用版本。

当前本仓正式采用：

- Architecture 2.1 — **FROZEN**；
- Numeric Contract v1 — **FROZEN / ADOPTED**；
- Numeric Profiles v1 — **FROZEN / ADOPTED**；
- Numeric Conformance Vector v1 — **FROZEN / ADOPTED**。

仍未正式采用/冻结：

- Unit Contract — **DRAFT**；
- Module/Capability Contract — **DRAFT**；
- Workspace/Attempt/Record/Result Contract — **DRAFT**；
- qzpack Contract — **DRAFT**。

不得：

- 自动升级 Frozen Contract；
- 把 ACTIVE Guide 当 Frozen Contract；
- 用中央 Guide 覆盖本仓 locked Frozen Contract；
- 实时采用或运行时依赖 `Qingzhou-contracts/main` 最新内容；
- 虚构 release/tag。

DRAFT Contract 必须明确标识为 DRAFT。有正式 release/tag 后，应锁定 release/tag + 对应精确 commit SHA。升级公共 Contract 后必须运行适用公共 Conformance 和本项目完整回归。

两者冲突时：**以本仓 locked Frozen 权威文件为准。**

依据：中央 `docs/GUIDE_INDEX.md`、`docs/governance/VERSIONING.md`。

## 4. 开工前最小必要读取（Minimum Necessary Reading）

### 4.1 统一读取顺序

新任务默认按以下**唯一**顺序建立上下文，**不要默认通读历史资料**：

```text
1. AGENTS.md（本文件）
2. TASK_STATE.md（当前任务）
3. 参考标准开发路线.md（本仓唯一总体产品开发路线）
4. STANDARD_ISSUES_REGISTER.md（标准问题）
5. platform-lock.json（治理基线）
6. HANDOFF.md（当前交接）
7. 当前任务直接相关的本仓文件 / 代码 / 测试
8. 中央 docs/GUIDE_INDEX.md
9. 只读取 GUIDE_INDEX 为当前任务路由的中央文件
```

- **Numeric 任务**再读取 `docs/统一判定规范.md`；
- 历史资料（`docs/history/`、`docs/audits/`、`docs/验收记录.md`）按需读取，**不属于默认必读**；
- 中央文件由中央 `docs/GUIDE_INDEX.md` 路由，**不得**要求每个普通业务 Bug 都通读整个 `Qingzhou-contracts`。

如任务涉及公共语义，按第 3 节的**双轨读取**执行：Frozen 权威文件走 locked SHA，ACTIVE 指南走 central 当前正式合并版本。

只有任务明确要求“升级中央 Contract 基线”时，才能通过独立治理任务修改 `PLATFORM_BASELINE.md` / `platform-lock.json`。

`参考标准开发路线.md` 是本仓**唯一**总体产品开发路线；不得再新建与其并列的第二份总体路线。

### 4.2 正式报告必须写平台 / Contract 预检查

后续正式 Design、Execution Report、Acceptance Report 不得省略“平台 / Contract 预检查”。至少记录：

- 当前业务仓 SHA；
- `platform-lock.json` / 中央锁定 SHA；
- 本任务相关 Frozen Contract；
- 适用 MUST / MUST NOT；
- 是否发现冲突及其分类；
- 是否需要中央 Contract 修改；
- 是否存在与当前任务相关的 Standard Issue：是 / 否；
- 涉及的问题编号；
- 本任务是否改变既有软件解释。

若任务确实与中央公共语义无关，也必须明确写：`本任务不涉及中央公共 Contract。`

## 5. 冲突分类

发现不一致时必须标记为以下之一：

- `LOCAL DEFECT`：本地实现违反已采用 Frozen Contract；修本仓；
- `ALLOWED PROJECT DIFFERENCE`：中央允许项目自定义，例如 Numeric Profile precision；不得为了表面一致强行统一；
- `REGISTERED DEVIATION`：已有正式登记且尚未关闭；按治理状态执行；
- `CENTRAL CONTRACT GAP`：真实业务需求无法被中央 Contract 正确表达；不得本地永久发明中央规则，应整理业务证据 / 案例 / Contract 缺口 / Candidate 返回中央仓。

如果问题同时影响三个产品、多平台公共语义或 Numeric / Unit / Module / qzpack / Record / Conformance 等公共能力，必须按 `CENTRAL CONTRACT GAP` 处理，由中央治理流程决定；本仓不得直接修改 Qingzhou-contracts 正式 Contract，除非任务明确切换到公共仓治理流程。

## 6. 新标准开发入口

任何**新增标准**或**实质修改既有标准支持范围**的任务：

> 必须按中央 `docs/governance/STANDARD_DEVELOPMENT_GUIDE_V0.1.md` 执行。

顺序：

```text
Stage A 标准整理
→ Stage B 软件接入设计
→ Stage C 实现
→ Stage D 正式验收
```

不得：

- 拿到 PDF 就直接写 Calculator；
- 跳过 Standard Mapping；
- 在 Mapping 中静默纠正标准；
- UI 先发明业务规则；
- Excel 建第二套算法；
- 未经正式验收就宣布 `SUPPORTED`。

标准支持状态只使用：`CATALOG_ONLY` / `MAPPING` / `READY_FOR_IMPLEMENTATION` / `IMPLEMENTED` / `SUPPORTED`，不得无证据跳级。

详细规则见中央指南，不复制进本文件。

**GB 16780—2021水泥专项冻结基准（2026-10-13 Owner批准）**：本仓 `standards/mappings/GB16780-2021/标准映射表_V1.2_修订稿.md` 是后续水泥计算、标准Rule、GUI、Excel及Golden的**已冻结业务映射权威**，不得擅自修改或绕过，V1/V1.1仅作历史。若出现标准勘误、可证明的映射/数学错误、重大业务风险或Owner改变决定，先说明证据与影响、获Owner明确批准，再以独立PR/新版本修订；不得为了适配现有代码或通过测试反改Mapping。**冻结仅约束业务语义，不意味着Stage B设计、Stage C实现、Stage D验收已经完成。**

### 6.1 标准映射的固定存放与入口

- 标准映射统一存放于 `standards/mappings/<标准号-年份>/`；延续 `GB16780-2021` 命名，程序标准 ID 保持既有值。
- 开展标准映射或相关实现任务时，先读 [映射总索引](standards/mappings/INDEX.md) 和对应标准目录的 `README.md`，确认现行批准版本；详细规则以 [映射目录规范](standards/mappings/README.md) 为准。
- 每个标准版本只设一个现行批准映射入口；草稿、历史稿、规则 JSON 和 Golden 不得冒充现行批准映射。已冻结文件不得借目录整理擅自改写、移动或重命名。
- 新增或批准替代映射时同步维护总索引与标准入口；映射批准状态不等于软件支持状态，不以目录整理改变产品路线或支持范围。
- 根目录只保留治理入口与唯一 `STANDARD_ISSUES_REGISTER.md`，不新增各标准映射正文、第二份问题台账或第二份总体路线。

**GB 29446—2019 现行批准业务映射：**[2026-10-18 已批准版](standards/mappings/GB29446-2019/标准映射表_2026-10-18_已批准.md)；批准及原字节 SHA256 见[标准入口](standards/mappings/GB29446-2019/README.md)。后续选煤 Rule、Calculator、UI、Word 和独立 Golden 依该映射核对，不能以旧 JSON、测试或软件习惯反改映射。普通页面不恢复企业建设属性合规填写或符合性主结论。

其他标准已有规则是**遗留待映射重审的工程基线**，不是已批准业务真值源；这不等于逐条断言现有规则错误。用户逐项批准映射后，按“批准映射 → 差异清单 → Stage B 设计 → Stage C 实现 → 独立 Golden → Stage D 验收”重整核算、判定及展示。该重审描述不是新增软件支持状态，五态枚举仍按第 6 节。历史评价及其规则快照不自动重算。

**2026-11-11 水泥本次有限发布阶段隔离例外：**因水泥 Stage D（含原生桌面与报告验收）尚未完成，水泥r3唯一未发布候选存于`standards/development/GB16780-2021/gb-16780-2021-r3-candidate.json`，只由显式测试/开发者隔离验收夹具读取，允许在该单一候选文件编辑；不是正式运行源或第二套长期发布源。`data/definitions/gb-16780-2021.json`恢复298a966已签名配套r1源原字节并保持只读，不将候选同时编辑/回写到生产data。2026-11-17 已核验既有签名私钥与产品公钥匹配。签名与正式验收条件齐备后，一次性原字节/规范化校验提升候选至data、签包并移除候选；其余标准的唯一可编辑生产机器源原则不变，scope-63/65仍只读。不得以此例外跳过交付一致性门禁、换公钥、造正式签名或提前开放水泥。身份与过程见[候选入口](standards/development/GB16780-2021/README.md)及[密钥匹配核验](docs/governance/GB21342_PRODUCT_IMPLEMENTATION_20261117.md#已消除的历史外部缺口与待确认项)。

仅显式开发或隔离验收入口可启用 `development_evaluation_scope`。此作用域在正常退出或异常时均须恢复调用者的状态。生产路径不得依赖该作用域，也不得通过改写正式评价集合来启用开发能力。

UI、Word 与未来可能的 Excel 中，标准相关字段名、单位、选项、说明和结果含义均来自现行批准映射；特殊命名须 Owner 明确特批并记录采用范围。各渠道尽量表达同一业务内容，仅布局、分页、展开方式可不同。Excel 本轮暂不实施新版工作簿，不因此删除已有后台安全能力。

跨标准共同软件标签“未达3级”的适用边界集中见[统一判定规范 §10](docs/统一判定规范.md)；各标准的阈值、比较方向和汇总仍由各自批准映射确定。

## 7. 标准问题与解释治理

开工前必须读取根目录 `STANDARD_ISSUES_REGISTER.md`，检查当前任务是否涉及已有 Standard Issue。

如果在标准映射、软件设计、Calculator、Golden Case、测试、Excel、用户实际使用或标准更新中发现新的疑似笔误、歧义、冲突、未规定、术语、引用或软件解释问题，必须先登记到 `STANDARD_ISSUES_REGISTER.md`，再完成正式实现说明。

每个问题必须明确分开记录“标准原文事实”“技术判断”“软件实现决定”。不得把内部技术判断或软件选择写成标准明文，不得在 Mapping、Rule、Calculator 或测试中静默纠正疑似标准错误。若问题会影响正式业务结果，必须能追踪：

```text
Standard Issue
→ Software Decision
→ Rule / Calculator
→ Test / Golden Case
```

修改既有解释时必须同步检查相关测试和历史结果兼容性。本规则只建立治理机制，不授权当前任务修复已登记问题。

`STANDARD_ISSUES_REGISTER.md` 保持独立文件，不得合并进 `AGENTS.md`、`HANDOFF.md`、knowledge 或 Mapping。

## 8. 桌面 UI 前置原则

后续涉及桌面 UI 的 Design / Execution / Acceptance，先读中央 `docs/GUIDE_INDEX.md`，再按其当前路由检查 UI 指南（当前为 `docs/ui/UI_DESIGN_GUIDELINES_V0.2.md`）、产品家族规格与适用验收清单。它们是 ACTIVE / EVOLVING 指南，不是 Frozen Contract；不得用历史 v0.1 取代当前路由。本轮选煤 Word 决定已由中央 [PR #13](https://github.com/adgo07/Qingzhou-contracts/pull/13) 同步 ACTIVE 产品规格 A-12 与适用清单，不改 `platform-lock.json`。

本仓相关要点：

1. 当前 Windows Desktop 默认 UI 技术栈为 PySide6；
2. 用户可见内容中文优先；普通 UI 不得默认泄露内部 `key / field / field_id / rule_id / internal_id`、Python 变量或调试标识；
3. 简单业务采用 `One-page first`，但不是所有标准强制单页；
4. 技术 trace、Numeric Profile、Calculator version、内部 Rule 采用渐进展示，**不删除审计能力**；
5. UI 设计优先满足真实用户任务，不按数据库、JSON 或代码结构组织普通页面；
6. UI 只能重组展示层信息，不得自行改变 Calculator / Domain Rule / Canonical / Numeric 语义或标准解释；
7. AI 不得因为 v0.1 的推荐 AppShell、页面示意或当前实现而拒绝合理的页面改进，也不得把推荐模式误当强制布局。

该 UI Guideline 不改变本仓 `platform-lock.json` 的 Frozen Contract 锁定语义。

### 8.1 跨标准指标符号显示（2026-11-12 Owner 确认）

用户可见的指标符号、公式、字段标签、校验提示、结果、历史详情与 Word/未来 Excel 均须按批准映射采用真实上标/下标，保持大小写及多字母复合角标完整；不得用下划线或普通基线文字冒充角标。机器字段、API、Schema 与存储标识保持原值，展示转换须转义用户文本。实施边界见[统一判定规范 §11](docs/统一判定规范.md)。

## 9. 知识沉淀入口

在标准开发、Mapping、Calculator、测试、UI、Excel 等任务中，如果产生**有长期价值**且**已有证据支持**的专业知识，允许顺手记录到本仓 `knowledge/`。

- 默认状态：`DRAFT`；
- 不要求每个任务必须产生知识；
- 不得为了 Knowledge 明显扩大主任务；
- 标准原文事实、官方资料、专业解释、工程建议必须区分；
- 知识文章不是 Calculator 的真值源或规则源，不得运行时解析 Markdown 决定业务结果。

详细规则见中央 `docs/governance/STANDARD_DEVELOPMENT_GUIDE_V0.1.md`，不复制进本文件。
