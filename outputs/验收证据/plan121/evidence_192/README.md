# evidence_192：证据相关度默认只排序不删除（2026-12-29）

按用户指示与确认的改法执行：`EVIDENCE_RELEVANCE` 开启时默认只按重排分排序、不删除任何条目；原“低于 `EVIDENCE_RELEVANCE_MIN_SCORE=-0.5` 且非最高分删除”保留为显式开关 `EVIDENCE_RELEVANCE_DROP=on`（默认关，`cfg.evidence_relevance_drop=False`）。分支 `evidence-relevance-rank-only`，基线 `00e08af3`。

## 改了什么

- `gpt_researcher/context/evidence_relevance.py`：`rank_evidence_entries` / `rank_context_text` 新增 `drop_below_min_score: bool = False`；仅 `True` 时按原逻辑剔除；`evidence_relevance_drop_enabled(cfg)` 读 `EVIDENCE_RELEVANCE_DROP` 环境变量或 `cfg.evidence_relevance_drop`（缺省 False）。`EVIDENCE_RELEVANCE=off` 行为不变（跳过整段，保持原序）。台账事件 `context.evidence_relevance` 字段不变，默认只排序时 `dropped=[]`。
- `gpt_researcher/stages/research_conductor.py`：调用 `rank_context_text` 时传入 `drop_below_min_score=evidence_relevance_drop_enabled(cfg)`。
- `tests/context/test_evidence_relevance.py`：原依赖默认剔除的用例改为“默认只排序不删”；新增显式 `drop_below_min_score=True` 才删、`EVIDENCE_RELEVANCE_DROP` 默认关/`on` 开、上下文文本默认保留全部、超过候选上限仍全部保留等用例（17 条）。
- 知识库同步：`04` 第 9 节新增第 4 项（2026-12-29 改默认 + 依据）、`05` 第 2 节第 7 步 / §5 配置表 / §9.3、`07` §6.1 追加实测与端到端两行。

## 复验读数（领域卷 3 题，新默认只排序 on / EVIDENCE_RELEVANCE=off / 显式 drop on）

模型 `deepseek-v4.1-flash`；重排 `127.0.0.1:8081`（bge-reranker-v2-m3）；资料袋服务 `p188_dossier_server.py` 指向领域卷 frozen（8790）。每题 3 种模式各 1 次。

| 题 | 模式 | 上下文要点 | 报告要点 | 干扰进报告 | 台账 kept/dropped |
|---|---|---:|---:|---:|---|
| DM103 | on（默认只排序） | 3/6 | 3/6 | 1 | 3 / 0 |
| DM103 | off | 3/6 | 3/6 | 1 | — |
| DM103 | drop（显式开） | 3/6 | 3/6 | 1 | 3 / 0 |
| DM104 | on（默认只排序） | 3/6 | 3/6 | 2 | 4 / 0 |
| DM104 | off | 3/6 | 3/6 | 2 | — |
| DM104 | drop（显式开） | 2/6 | 2/6 | 1 | 2 / 2 |
| DM108 | on（默认只排序） | 5/6 | 5/6 | 1 | 4 / 0 |
| DM108 | off | 3/6 | 3/6 | 1 | — |
| DM108 | drop（显式开） | 2/6 | 2/6 | 1 | 2 / 2 |

对照 old（`evidence_191/e2e` 旧剔除开 on 组）：DM104 报告要点 2/6 → 新默认 3/6；DM108 2/6 → 5/6；DM103 3/6 持平；干扰事实进报告数 1/1、2/2、1/1 与旧 off 组一致、未升高（DM104 2 vs 1 为与旧 off 相同的 2）。显式 drop 组复现旧剔除结果（DM104/DM108 2/6、DM103 未触发 3/3/1），证明回滚路径仍可用。

## 测试与检查

- 定向：`tests/context` + `tests/tools/test_comment_sync.py` 152 passed / 1 skipped；`test_evidence_relevance.py` 17 passed。
- 全量非联网非集成：**1,416 passed / 1 既有失败**（`tests/eval_scorers/test_plan69_tooling.py::test_v3_frozen_volume_loads_with_pinned_sha`，v3 指纹既有问题；基线 1,413 + 新增 3 条用例）。
- `check_comment_sync.py` 415 文件 0 违规；`kb_check.py` 通过；`check_file_placement.py` 通过。
- 服务已清理：重排器 PID 21040、后端/资料袋由脚本退出；Ollama 为外部已启动进程。

## 局限

领域卷 3 题各单次、单模型，非统计结论；耗时/字数只作记录、不作能力门槛；只证明“默认只排序不再误删含答案要点的证据文档”这一机制，不宣称普遍保证。

## 文件

- `e2e/run_e2e.py`、`e2e/e2e_run.log`、`e2e/e2e_summary.json`、`e2e/results/<task>_<mode>/`（report.md、context.txt、run.json、task_log.json）
- `e2e_comparison.json`（与 evidence_191 对照）、`pytest_full.log`
