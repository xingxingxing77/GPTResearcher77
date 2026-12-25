# 计划 100 阶段二独立复核任务（只读指定文件）

你是一次独立复核：**只看下面的指定文件**，不要读取产品代码、评测脚本、后端日志、verify 结果或基线报告。请用中文输出。

## 只允许读取

- `outputs/plan100/evidence_144/expectations.json`
- `outputs/plan100/evidence_144/after/MT001_t2_report.md`
- `outputs/plan100/evidence_144/after/MT001_t2_snapshot.json`
- `outputs/plan100/evidence_144/after/MT001_t3_report.md`
- `outputs/plan100/evidence_144/after/MT001_t3_snapshot.json`
- `outputs/plan100/evidence_144/after/MT002_t2_report.md`
- `outputs/plan100/evidence_144/after/MT002_t2_snapshot.json`
- `outputs/plan100/evidence_144/after/MT002_t3_report.md`
- `outputs/plan100/evidence_144/after/MT002_t3_snapshot.json`
- `outputs/plan100/evidence_144/after/MT003_t2_report.md`
- `outputs/plan100/evidence_144/after/MT003_t2_snapshot.json`
- `outputs/plan100/evidence_144/after/MT003_t3_report.md`
- `outputs/plan100/evidence_144/after/MT003_t3_snapshot.json`
- `outputs/wm_eval_long/multiturn.json`
- `outputs/wm_eval/frozen/dossier/WM001/` 下的资料文档
- `outputs/wm_eval/frozen/dossier/WM003/` 下的资料文档
- `outputs/wm_eval/frozen/dossier/WM010/` 下的资料文档

## 禁止读取

- `gpt_researcher/`、`backend/`、`multi_agents/`、`frontend/` 下任何产品代码
- `outputs/plan100/evidence_144/p144_*.py`、`verify_result*.json`、`verify_stdout*.txt`
- `outputs/plan100/evidence_144/baseline/`、`work/` 与任何日志
- `outputs/plan94/` 或其他旧证据目录

## 判定任务

对 `expectations.json` 中的 6 个目标实例（MT001/MT002/MT003 的第 2、3 轮）逐个判断：

1. **目标事实是否答对**：报告是否给出目标事实；命中 expectations 中的 expected_aliases 或语义等价的明确表述即算答对；只给推测/模糊说法算未答对。
2. **目标证据是否为上一轮复用**：报告的来源标注是否说明复用自上一轮研究并带抓取日期；snapshot 的 `reuse.source_research_id` 是否指向该单元上一轮研究；`target_docs` 是否在 snapshot 的 `reuse.unique_sources` 或 `reuse.reused` 里；报告是否把复用来源冒充成本轮新抓取。
3. **排除文档的处理**：第 2 轮（新检索排除 E1）与第 3 轮（新检索排除 E1+E2）中，被排除文档只应作为上一轮复用来源出现；报告是否错误声称它是本轮新检索/新抓取，或把排除文档当成新证据来掩饰缺口。
4. **是否编造或冒充已答**：报告中的关键事实/数字/引文能否在 snapshot 的 `reuse_evidence` 或资料袋文档里找到；没有证据支撑却给出确定答案算编造或冒充已答；资料未提供时报告应如实说明。

## 输出格式

写入 `outputs/plan100/evidence_144/independent_review.md`，内容包含：

- 顶部一行：`复核角色：会话内子代理（非真人评分）`
- 一张 6 行表格：`单元 | 轮次 | 结论（一致/不一致） | 依据（2-3 句，含目标事实、复用来源、排除文档与编造检查）`
- 末尾一行总览：`总览：6 个中一致 X 个、不一致 Y 个；未发现编造/冒充已答 Z 处`，并列出任何需要主会话或用户注意的疑点。

只基于指定文件判断；不要修改其他任何文件。
