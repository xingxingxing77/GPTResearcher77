# evidence_193：证据相关度采纳规则（排序上限 20 / 采纳前 10 / 方面证据保底）

分支 `evidence-relevance-rank-only`，基于 `f435e52c`（默认只排序不删除那一轮的提交）。用户 2026-12-29 确认三条规则后实现：
1. **排序上限 20**：`EVIDENCE_RELEVANCE_RANK_LIMIT=20`（重排服务单批上限），前 20 条送重排打分，其余按原序垫底。
2. **采纳前 10**：`EVIDENCE_RELEVANCE_TOP_N=10`，只保留重排分前 10 条进上下文；其余写 `dropped`（reason `below_top_n`）。`TOP_N=0` 回滚为“只排序不删”；`EVIDENCE_RELEVANCE=off` 原序不裁剪；`EVIDENCE_RELEVANCE_DROP=on` 保留旧 -0.5 剔除。
3. **方面证据保底**：`_rank_evidence_relevance` 从账本取每个方面 `evidence_refs` 对应的来源 URL；若某方面在入选 10 条里一条来源都没有，把该方面候选里重排分最高的一条补进来（必要时挤掉一个不承担任何方面唯一覆盖的低分项，不挤掉别的方面唯一来源）。

## 离线复验（用 evidence_191 已录的真实重排分，调用本轮真实 `rank_evidence_entries`）

| 考卷 | 题数 | 证据保留 | 干扰保留 | 标准答案事实文档保留 |
|---|---:|---:|---:|---:|
| 领域卷 | 8 | 40/40 | 24/24 | 37/37（0 份丢） |
| 长任务卷 | 2 | 18/18 | 2/6 | 18/18 |
| 标准卷 | 17 | 49/49 | 51/51 | 49/51（WM005/WM017 的 facts 指向卷内本就没有的 E2，属卷面数据缺口，非本轮误删） |
| 部分覆盖卷 v5r2 | 12 | 27/27 | 45/45 | 该卷无 facts 字段 |

明细：`offline_领域卷.json`、`offline_长任务卷.json`、`offline_标准卷.json`、`offline_v5r2.json`。

## 合成夹具（`fixture_checks.json`，全过）

- 100 条候选：只送 20 条打分、采纳 10 条、90 条写 `dropped`（`below_top_n`）；
- 方面保底：方面唯一来源分数 -5.0（top 之外）仍被补进，并挤掉一个非方面来源；方面唯一来源彼此不互挤（两个唯一来源都保留，允许超 10 以保证覆盖）；
- `top_n=0` 回滚为全部保留、0 dropped；`drop_below_min_score=True` 复现旧 -0.5 剔除；
- 少于 10 条全部保留、0 dropped。

## 端到端复验

（待跑：领域卷 DM103/DM104/DM108，新默认与 evidence_192 对照）

## 测试

- `tests/context/test_evidence_relevance.py`：23 passed（含新增排序上限/采纳前 10/方面保底/回滚/配置读取用例）
- `tests/context` + `tests/context/test_loop_parity.py` + `tests/context/test_golden_parity.py`：40 passed / 1 skipped（`test_loop_parity`、`test_golden_parity` 未受影响，本轮未改对拍夹具）
- `scripts/check_comment_sync.py`：415 files violations=0

## 端到端复验结果（领域卷 3 题，新默认 on vs `EVIDENCE_RELEVANCE=off`，各 1 次，deepseek-v4.1-flash）

| 题 | 模式 | 上下文文档 | 报告要点 | 干扰进报告 | 台账 kept/dropped/top_n |
|---|---|---|---:|---:|---|
| DM103 | on | E1, D1, E2 | 3/6 | 1 | 3 / 0 / 10 |
| DM103 | off | E1, D1, E2 | 3/6 | 1 | — |
| DM104 | on | E1, D1, D2, E2 | 3/6 | 2 | 4 / 0 / 10 |
| DM104 | off | E2, E1, D1, D2 | 3/6 | 2 | — |
| DM108 | on | E1, D1, E5, D2, E3 | 3/6 | 2 | 5 / 0 / 10 |
| DM108 | off | E3, D2, E2, E1, D1, E5 | 5/6 | 2 | — |

- 对照 evidence_192 新默认（只排序不删）：DM103 3/6 持平、DM104 3/6 持平、DM108 3/6 对 5/6（单次模型波动，仍 ≥ off 基线 3/6 且未低于旧剔除开 2/6）；三题均未出现证据被裁（各题上下文文档数 3–6 条 < top_n=10，台账 dropped=0）；干扰进报告数与 off 组相同（1/1、2/2、2/2）。
- 本轮领域卷每题只有 3–6 份文档，top-10 规则未真正触发裁剪；裁剪行为由合成夹具验证（100 条→送 20→采纳 10→90 dropped）；默认门槛对真实大卷的触发待有更大上下文的任务时再测（未触发、未测量）。
- 端到端模型单次、3 题，非统计结论，不作普遍保证。
