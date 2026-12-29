# evidence_191：证据相关度剔除侧验收（2026-12-29）

按 2026-12-28 排期第 2 位启动（用户 2026-12-29 指示“合并并开启下一项排期”）。只读测量，未改产品代码。

## 方法

对存档考卷中的 4 套资料袋任务，用产品现行 `rank_evidence_entries` / `rank_context_text`（门槛 `EVIDENCE_RELEVANCE_MIN_SCORE=-0.5`，候选上限 10，每条 500 字，超时 15 秒）接本机重排器 `http://127.0.0.1:8081`（bge-reranker-v2-m3，20 条以内整卷候选）实测，按文档编号前缀 `-E` / `-D` 区分 evidence / distractor。

## 结果

| 考卷 | 题数 | evidence 被剔除 | distractor 被剔除 | fallback | 说明 |
|---|---:|---:|---:|---:|---|
| 部分覆盖卷 v5r2（-0.5 门槛的校准集） | 12 | 0/27 | 2/45 | 0 | 复现原校准读数（evidence 最低 -0.276，最高分 8.294；distractor 最低 -0.829） |
| 标准卷 | 17 | 0/49 | 15/51（标题+正文口径）/ 12/51（原区分口径） | 0 | 证据最低分 3.735、最高 8.809；distractor 最高 6.408，多数干扰分仍高于门槛 |
| 长任务卷 | 2 | 0/18 | 1/6 | 0 | 无证据被剔除 |
| 领域卷 | 8 | **20/40** | 14/24 | 0 | 证据文档 E2–E5 大量低于 -0.5 被剔除，其中含多条 `facts` 目标事实（DM101-F3/F6、DM102-F3/F5、DM103-F4/F5/F6、DM104-F3–F6、DM105-F6、DM106-F4/F5、DM107-F5/F6、DM108-F3/F6） |

详细读数：`measure_12_tasks.json`、`measure_standard_17.json`、`measure_other_exams.json`、`measure_other_exams_product_format.json`。

## 发现

1. 剔除侧在 v5r2、标准卷、长任务卷上成立：0 份 evidence 被剔除，部分低分 distractor 被剔除。
2. **领域卷出现反例**：8 题均有多份 evidence 被 -0.5 门槛剔除（20/40），且被剔文档包含 `facts` 里的目标事实（如 DM103 的 38 毫克、DM104 的 62%/5.8 克/97%、DM108 的 0.11/38%）。原因：领域卷题目多为「原因/为何」类解释题，单份证据与查询的字面重排分天然偏低，门槛按原始分一刀切不适用于该题型。按现行产品行为，这些文档在最终上下文渲染前就会被剔除，报告拿不到这些事实。
3. 该现象属于“剔除侧验收暴露的机制问题”，需要用户决定处理方式（调门槛/按题型分层/回退只排序不剔除/维持现状记录已知限制），按 §0.3 未擅自改产品行为。

## 环境

- 2026-12-29 启动重排器：`E:\Hugging Face\reranker-native\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8081 --workers 1`（工作目录 `reranker/`，显式 `RERANK_MODEL_DIR`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`），`healthz=200`，测量完成后已按 PID 26276 终止。
- 本轮只用到重排器；未调用模型、未访问 Qdrant/Ollama（二者当前不可达）。
- 未改产品代码、未写知识库指标（等待用户裁定验收范围与反例处理）。
