# 计划 108 证据目录（evidence_158）

- 日期：2026-12-21
- 开工提交：`f8d7d46`（任务 1 新入口与旧入口封装）
- 计划：`方案/智能体循环与工具调用层重构/108-模型调用统一入口-2026-12-20.md`
- 任务 1 验证（开工前复跑）：`tests/tools/test_model_gateway.py`、`tests/test_llm_max_tokens.py`、`tests/test_llm_usage_tracking.py`、`tests/test_nebius_provider.py`、`tests/events` 共 34 passed；对拍 `tests/context/test_golden_parity.py` + `tests/context/test_loop_parity.py` 11 passed。
- 任务 2 迁移前调用点清点（`grep -rn "create_chat_completion(" gpt_researcher backend --include=*.py`）：见 `migration_table.md`。
