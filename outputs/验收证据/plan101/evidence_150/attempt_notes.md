# 失败尝试记录（evidence_150）

1. `PE07_attempt1_factcheck_empty_response/`：事实核查连续空响应 10 次，原因 `call_model` 未传 `max_tokens`、默认 4000 被思考链耗尽；归档后修复 `llms.py` 并重跑成功。该修复超出计划 101 白名单。
2. `../injected/attempt1_no_section_issue.json` 与 `attempt1_llm_calls.jsonl`：注错夹具第一版只报引言/结论，未报章节矛盾；第二版把章节内矛盾写明确后通过。
3. `langgraph_harness_nameerror_re_summary.txt`：LangGraph 汇总脚本漏 `import re` 导致汇总阶段报错；运行原始文件完整，修复脚本后从落盘数据重建汇总。
