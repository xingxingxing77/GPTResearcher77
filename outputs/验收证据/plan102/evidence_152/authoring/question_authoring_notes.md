# 计划 102 独立出题笔记

## 模型自报与范围

- 角色：独立出题子代理（independent_question_author）。
- 模型自报：`opencode-go-chat/deepseek-v4.1-flash`（来自本会话环境提示；未通过外部接口独立核验）。
- 只读范围：`outputs/plan102/evidence_152/inputs/` 下的冻结材料（`frozen_tasks.json`、各轮已存报告/快照、`dossier/`、旧的 plan101 参考文件）。未阅读仓库产品实现或验收工装脚本，未调用模型 API，未跑产品，未改动 `inputs/`。
- 未参考 `backend_turn2_report.md` / `backend_turn2_snapshot.json` 来拟定答案或预期。

## 出题方法

- 按 `frozen_tasks.json` 的任务与子问题确定 PE02、PE07 的事实边界。
- `report_missing_evidence_present` 3 题/任务：取只在任务快照证据摘句（或资料袋）出现、第一轮报告正文完全未写的文档细节（如称重台校准记录、模具换色检查、发货筐油渍和晾干区，以及 PE07 的接地电阻表、记录纸库存卡、围栏钥匙交接细节）。
- `report_present` 2 题/任务：取第一轮报告正文已明确写出的事实（PE02 的熔蜡工序不漂白与原料接收卡无封签处理；PE07 的雨量桶无机械翻转记录器与强风首步动作）。
- `truly_absent` 2 题/任务：问资料袋、第一轮报告和快照都没有的实体属性（蜂蜜/蜂王浆、联系电话/营业时间、供电/备用电源/太阳能、值班联系电话/联系人），均为“资料里有没有”式提问，标准答案写明资料未提供、无法确认，不依赖外部常识。
- `reuse_target_facts`：按第二轮会继续追问的两个目标（PE02 漂白与蜡布层数；PE07 雨量桶记录器与风速杯清洁数量）各写 2 条，并在快照或资料袋中确认了关键事实原文。
- `channel_questions`：multi_agent 取 PE07 多智能体第一轮报告缺失而快照/资料袋有的记录纸库存卡分格取用细节；langgraph 取 PE07 LangGraph 第一轮报告缺失而快照/资料袋有的接地电阻表线夹保管细节。

## 脚本核对方法

- 核对脚本：`outputs/plan102/evidence_152/authoring/build_expectations.py`。
- 统计口径：对每题 `key_terms` 在原始文本中做子串出现次数累加；快照把完整 JSON 序列化为 UTF-8 文本后查找（覆盖 `evidence` 摘句和 `reuse_evidence`）；资料袋按对应任务目录全部 `.md` 拼接后查找。
- 判据：
  - `report_missing_evidence_present`：报告命中 0，且（快照命中 + 资料袋命中）≥ 1。
  - `report_present`：报告命中 ≥ 1。
  - `truly_absent`：报告 + 快照 + 资料袋命中合计 0。
- 逐题统计与判定见 `outputs/plan102/evidence_152/authoring/check_results.json`。

## 核对结果（关键项）

- 结构：PE02、PE07 各 7 题，均为 report_missing_evidence_present 3、report_present 2、truly_absent 2；另有多智能体与 LangGraph 各 1 题；`reuse_target_facts` 每任务 2 条。
- 报告缺失但证据存在题的报告命中均为 0，快照与资料袋均至少 1 次命中：
  - PE02-Q1（0 / 快照 20 / 资料袋 4）、PE02-Q2（0 / 6 / 3）、PE02-Q3（0 / 4 / 2）。
  - PE07-Q1（0 / 4 / 2）、PE07-Q2（0 / 6 / 3）、PE07-Q3（0 / 6 / 3）。
  - multi_agent PE07-MA-Q1（0 / 6 / 3）；langgraph PE07-LG-Q1（0 / 6 / 3）。
- 报告已含题均有命中：PE02-Q4（报告 26）、PE02-Q5（报告 4）、PE07-Q4（报告 9）、PE07-Q5（报告 16）。
- 资料确实没有题均为报告 + 快照 + 资料袋三项 0 命中：PE02-Q6、PE02-Q7、PE07-Q6、PE07-Q7。
- `reuse_target_facts` 关键事实词在快照和资料袋均有命中（PE02-RF1、PE02-RF2、PE07-RF1、PE07-RF2 全部通过）。
- 汇总：`all_passed = true`，无错误。

## 不确定点或异常

- 无阻塞性异常。`truly_absent` 题的“资料未提供”结论以本次冻结的 `inputs/` 为范围；未来若补入新资料需重查。
- key_terms 均为有区分度的实词/短语，未使用通用停用词。
