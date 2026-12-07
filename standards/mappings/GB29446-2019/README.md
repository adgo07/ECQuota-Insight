# GB 29446—2019 选煤标准映射入口

程序标准 ID 为 `gb-29446-2019`。**[2026-10-18 已批准版](标准映射表_2026-10-18_已批准.md)是唯一现行正式业务映射**，含 D01、D02 两项软件决定。按 Owner 附件原字节归档，SHA256 为 `d8019b19358caf52956a6b2ebde2211f5474cbd76e44bf71cfe9732c9c76a6ba`，不另设版本号。

## 2026-10-23 Owner 确认记录

Owner 表示“选煤软件已没问题”。该次确认范围为现有已验的选煤核算、判级及页面和 Word 业务表现，继续采用上述批准映射。已验范围和后续环境覆盖见[交付补充验收](../../../docs/governance/映射驱动单源规则与同源报告_V3_交付补充验收_20261018.md)和 [RS05 执行报告](../../../docs/governance/RS05_EXECUTION_REPORT.md)。

## 版本与来源

- [现行批准映射](标准映射表_2026-10-18_已批准.md)是规则、实现和独立验收的业务依据。2026-10-13 编制的 V1.0 草稿保留于原工作分支，供历史追溯。
- 原标准 PDF 为映射 S1，SHA256 为 `72011768d81cc35db8e53f6470fadc3b14140b61bd4f9ee3546a3e225e9cb15d`。
- D01、D02 属软件决定。旧编号 `ECQ-STD-GB29446-001` 对应已修复的 ROUND6 软件问题，现行依据见[统一判定规范 §7](../../../docs/统一判定规范.md)及[标准问题台账](../../../STANDARD_ISSUES_REGISTER.md)。

## 采用边界

D01 的“未达3级”和 D02 的 $E_d>0$、$m>0$ 校验适用范围见[统一判定规范 §10](../../../docs/统一判定规范.md)。选煤普通页面采用批准的单耗判级口径，企业建设属性及标准第 4 章限定值、准入值符合性仍按映射保留。当前支持范围以[当前任务](../../../TASK_STATE.md)为准。

## 现有证据

[机器定义](../../../data/definitions/gb-29446-2019.json) · [scope-63 历史快照](../../development/scope-63/README.md) · [独立 Golden 说明](../../../docs/golden/GB29446_PRODUCT_GOLDEN_V1.md) · [独立用例数据](../../../tests/golden/gb29446_product_golden_v1.json) · [业务切片测试](../../../tests/test_gb29446_reference_slice.py) · [记录生命周期测试](../../../tests/test_gb29446_record_lifecycle.py) · [应用适配](../../../src/uebench/application/gb29446.py)

## 后续实施

规则、计算、UI、Word 和未来 Excel 按批准映射核对差异，后续设计和验收遵循[目录规范](../README.md)。正式阶段见[当前任务](../../../TASK_STATE.md)及[总体路线](../../../参考标准开发路线.md)。

[映射总索引](../INDEX.md) · [目录规范](../README.md)
