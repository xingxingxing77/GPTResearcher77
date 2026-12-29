# 同开复验（evidence_188）：记忆块移出编号来源 + 网页/文档相关度排行与最低纳入标准

日期：2026-12-27
模型：`deepseek-v4.1-flash`（`https://opencode.ai/zen/go/v1`）；重排器 `http://127.0.0.1:8081`（bge-reranker-v2-m3 本机 CPU）。
隔离集合：`coexist_eval_188`，scope `coexist188`；主库 `gptr_memory_eval_v4_expanded2` 保持 243 条、产品默认集合 `gptr_episodic_v1` 保持 0 条，全程未写。
固定任务：PE02 冻结任务（`outputs/评测资产/工作记忆/部分覆盖卷/v5r2/frozen/tasks.json`）与同会话第二轮查询（`outputs/验收证据/plan102/evidence_152/inputs/inputs/plan101_expectations.json`）。资料服务 `127.0.0.1:8790`、后端 `127.0.0.1:8100`、重排器 `127.0.0.1:8081`、Ollama `127.0.0.1:11434`。
本次改动（2026-12-27 用户批准，按会话步骤直接开发）：
1. 记忆块改为背景区：`_prefix_memory` 把记忆块与资料缺口说明包进 `<background_context>`；渲染层单独渲染、不编号、不显示来源地址、不进 `sources`/References；提示词同步写明背景区不得编号、不得列入 References、只能作背景线索提及。
2. 清理旧摘要残留：任务记忆快照的引句（`answer_quote`、slot 引句、`report_absences.quote`）去掉 URL 与 markdown 链接；摘要文档正文不再拼 `相关来源：URL`；缺口说明措辞改为中性的“历史背景资料”。
3. 证据相关度排行：新建 `gpt_researcher/context/evidence_relevance.py`，在最终上下文上做一次重排（候选上限 10、每条前 500 字、超时 15 秒），分数从高到低排序（同分保原序），低于最低纳入标准 `-0.5` 且非最高分的条目剔除并记台账 `context.evidence_relevance`；失败回退原序不剔除；回滚 `EVIDENCE_RELEVANCE=off`。

## 1. 四组读数

| 组 | 耗时（秒） | 报告字数 | 上下文块 | 背景区块 | 记忆块数 | 复用块数 | 同 URL 重复 | 证据相关度排行耗时（秒） | 剔除条数 | 旧摘要 URL 在报告/References |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| 长期记忆关 | 136.2 | 5876 | 4 | 0 | 0 | 0 | 0 | 1.453 | 0 | 否 |
| 长期记忆开（判定关）第一轮 | 142.3 | 5843 | 5 | 1 | 0 | 0 | 0 | 1.797 | 0 | 否 |
| 长期记忆开（判定关）同会话第二轮 | 146.8 | 3849 | 3 | 1 | 0 | 3（均带 `[复用 · 上一轮 2026-12-27]`） | 0 | 1.375 | 0 | 否 |
| 长期记忆开（默认判定）第一轮 | 162.5 | 6432 | 5 | 1 | 0 | 0 | 0 | 1.859 | 0 | 否 |

注：耗时只记录，不作门槛。时间线文件在 `results/<label>/task_timeline.json`，任务日志 `task_log.json`，原始上下文 `context.txt`，快照 `snapshot.json`。

## 2. 与改动前（evidence_187）对照

| 项目 | evidence_187（改动前） | evidence_188（改动后） |
|---|---|---|
| 旧摘要是否进 References | 同会话第二轮与默认判定组 `[1] [记忆] …old-summary`，把本轮来源挤成 `[2]`–`[4]` | 四组 References 均无旧摘要；第二轮 References 仅列 `[1]`–`[3]` 本轮复用来源 |
| 旧摘要是否被编号引用 | 正文多处 `（[1](https://example.invalid/coexist-187/old-summary)）` | 报告全文无 `example.invalid`，无编号指向记忆；以“背景摘要”“上一轮研究的背景摘要曾提及”文字说明 |
| 记忆块位置 | 作为 block0 证据块注入 | 包在 `<background_context>` 背景区、不编号、不显示来源地址；证据区从 1 开始编号 |
| 末尾声明引句 / 快照引句带旧摘要 URL | 有（`旧摘要未提供漂白信息……（[1](https://…old-summary)…）`） | 四组快照 `old-summary` 出现 0 次；声明引句不含 URL |
| 上下文顺序 | 原检索顺序 | 证据区按重排分从高到低：PE02 组 `E1 5.593 > D3 4.011 > D1 3.246 > D2 2.738`（第二轮 `E1 6.039 > D1 4.449 > D3 1.967`） |
| 证据相关度排行耗时 | 无 | 1.375–1.859 秒/次，整轮总耗时 134.6–161.2 秒，约增 1%–1.5%（耗时只记录） |

## 3. 结论

- 旧摘要不再进入 References、不再占 `[n]` 编号、不再以 URL 形式出现在报告与任务记忆快照；报告仍会把它当“背景摘要”提及（符合“背景线索可文字说明”的约定）。
- 证据相关度排在四组内均只跑一次、耗时约 1.4–1.9 秒，排序生效（首位为熔蜡工序说明）；本组任务最高分均高于最低纳入标准，未发生剔除（`dropped=0`）。
- 同会话第二轮复用仍生效（复用块 3、均带 `[复用 · 上一轮 2026-12-27]` 标注、跳过检索数见 `run.json`），同 URL 重复 0。
- 局限：仅 1 个固定任务 PE02、四组单次运行，不作普遍保证；门槛 -0.5 的校准来自 12 个固定资料袋任务（evidence 最低 -0.28、distractor 最低 -0.83，门槛 -0.5 时 evidence 剔除 0/27、distractor 剔除 2/45）；未触发剔除，未测量剔除侧效果。

证据：`outputs/统一验证/同开检查/evidence_188/results/{off_turn1,on_gate_off_turn1,on_gate_off_turn2,on_default_gate_turn1}/`；MANIFEST 见同目录 `MANIFEST.json`。`evidence_187` 只读保留。
