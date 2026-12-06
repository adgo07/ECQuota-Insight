# 维护与验收工具

- 候选构建与正式发布从 `scripts/build_candidate.ps1` 及对应的 GitHub Actions 工作流进入。版本、随包定义、发布说明和产物核验工具由这些入口调用。
- 当前机器规则的范围检查使用 `tools/check_delivery_scope.py`，开发索引校验使用 `tools/build_development_manifest.py --check`。原文和限额的人工核验可使用 `tools/source_review/`、`tools/check_published_rules.py` 与 `tools/inspect_quota_trials.py`。
- `verify_scope.py` 用于核对历史目录、对应定义及原文。历史确认表可用 `publish_confirmed_rules.py --data-dir <历史工作区>` 只读核验。`review_confirmed_rules.py` 中的审阅状态写入适用于独立历史工作区。
- 旧批次草案重建、规则精化和范围改写见[清理前的工具目录](https://github.com/adgo07/ECQuota-Insight/tree/a9f5b44b1d88fdb3cf503576506dc3830cdba2d8/tools)。这些脚本使用当时的原文目录、工作数据和审批流程。现行规则维护以批准映射及 `data/definitions/` 为入口。
