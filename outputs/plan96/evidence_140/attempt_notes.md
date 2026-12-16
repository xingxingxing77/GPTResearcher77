# 证据尝试记录

- attempt1（`attempts/attempt1_base_f6be4fe/`）：2026-12-16 18:34–18:46 在 HEAD `f6be4fe` 上跑通的版本；验收途中并行会话提交 9ca785f，把计划 97 的 `WORKING_MEMORY_LLM_REWRITE` 默认从 true 改为 false（且第 2 轮快照出现 `llm_rewrite.enabled=true`）。按“验收期间产品代码变化则该轮读数作废、全部重跑”，整轮作废并保留原始文件，不用于结论。
- attempt2（本目录根下的结果）：基于最终 HEAD `649c3b7` 重新跑三轮页面场景，读数以 attempt2 为准。
