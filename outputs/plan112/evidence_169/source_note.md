# 改动前读数来源（计划 112）

- 14 道常见题（PE02/PE07 各 7 道）的改动前读数取自 `outputs/plan102/evidence_152/results/followup_answers.json`，复制件在 `before_readings/plan102_followup_answers.json`，SHA 与旧证据逐字节一致。
- 4 道搜索边界题的改动前读数取自 `outputs/plan103/evidence_153/results/after/`，复制件在 `before_readings/`，三个文件与旧证据 SHA 一致；搜索次数改动前 16 次来自旧证据的 `work/after_search_p1/key_stub/inject_marker.jsonl`（1 行补丁 + 16 次实际搜索）。
- 本轮改动后结果：`results/`（14 道 common、4 道 no-key、4 道 key-stub）与 `results/raw/` 原始响应；搜索次数来自 `work/search_key_stub_p1/inject_marker.jsonl`（1 行补丁 + 8 次实际搜索）。
- 独立复核：`independent_recheck_169.json`（独立子代理从原始响应、日志与标记文件复算，数值与 `verify_result.json` 一致）。
- 说明：4 道 key-stub 题每题模型发出 2 个 quick_search 工具调用；改动前每个工具调用触发 2 次搜索（每题 4 次），改动后每个工具调用触发 1 次搜索（每题 2 次），合计 16→8。`metadata.tool_calls[].search_metadata` 结构一致，模型改写的查询词不保证逐字相同；顶层 metadata 的 `short_term_memory_status` 来自计划 105，不属于本轮判据。
