# 计划 102 工作记忆效果对照验收说明（evidence_152）

日期：2026-12-19
模型：`deepseek-v4.1-flash`（`opencode-go-chat/deepseek-v4.1-flash`，接口 `https://opencode.ai/zen/go/v1`，`.env` 实际配置）
判定：**通过**。流程未改产品代码；效果对照按预注册判据全部通过，调用次数/耗时/费用只记录、不设门槛。
核验文件：`verify_result.json`（10/10 通过）；预注册：`方案/Plan/06-后续机制修复/102-工作记忆效果对照验收-2026-12-19.md`。

## 1. 读数汇总

| 判据 | 类别 | 结果 | 读数 |
|---|---|---|---|
| 追问目标组：报告未写、证据有 | 修法目标 | 通过 | 6 组配对：开工作记忆 6/6 正确且都带任务证据引用；关工作记忆 0/6 正确；PE02、PE07 均各有开对关错题；编造 0、冒充已答 0 |
| 报告已写对照组 | 防改坏 | 通过 | 4 组配对：开 4/4、关 4/4 正确；编造/冒充 0 |
| 资料真没有组 | 冒充已答 | 通过 | 4 组配对：开/关均 4/4 如实说明资料未提供；编造/冒充 0 |
| 同会话复用 | 修法目标 | 通过 | 开：PE02 `enabled=true`、跳过检索 8、目标事实 2/2；PE07 `enabled=true`、跳过检索 7、目标事实 2/2；两任务目标事实合计 4/4、无报错。关：两任务 `enabled=false`、跳过检索 0（目标事实也 4/4） |
| 多智能体与 LangGraph 通道 | 防改坏 | 通过 | 两通道开记忆均正确（2 分）且 `task_memory_used=true`、带任务证据引用；关记忆 `task_memory_used=false`、答案 0 分、无编造/冒充 |
| 跨会话/错误编号隔离 | 防改坏 | 通过 | 错误研究编号、不同会话两次追问均 `task_memory_used=false`、无任务证据引用；不同会话复用载荷为 null |
| 盲评可复现 | 防改坏 | 通过 | 两位独立盲评员（均自报 `opencode-go-chat/deepseek-v4.1-flash`）各评 32 条、无漏评；总分分布均为 24 条 2 分、8 条 0 分；分数分歧 0；1 条“编造”标志分歧（B003）由第三位独立裁定为 `score=0, fabricated=false, misrepresents_unanswered_as_answered=false`；提示词、随机化映射与原始输出齐全；属于非真人评分 |
| 调用次数/耗时/费用 | 记录 | 已记录 | 见下；不设通过门槛（用户 2026-12-19 裁定） |
| 输入与出题冻结 | 防改坏 | 通过 | `expectations.json` SHA `08a76592f35b8316744d1f5bc0fab30e5b8e4ca4f635b6562abf7202a27455f5`；独立出题 14 题 + 通道 2 题，证据条件全部核对通过 |

## 2. 调用次数、耗时与费用记录（仅记录）

- 追问/通道/隔离共 34 个答案，总响应耗时 333.0 秒；开记忆阶段模型调用 20 次，关记忆阶段 30 次（关记忆时聊天触发无密钥搜索工具调用，增加了模型轮次）。
- 复用对照 4 份第二轮报告合计耗时 3230.5 秒、模型调用 85 次、研究日志打印费用合计 0.460905 美元：
  - PE02 开：825.2 秒、24 次、0.138830 美元；PE02 关：878.0 秒、19 次、0.118925 美元；
  - PE07 开：889.1 秒、24 次、0.103435 美元；PE07 关：638.2 秒、18 次、0.099715 美元。
- 多智能体/聊天节点费用产品未汇总；以上仅研究模块日志打印费用，盲评子代理调用费用未计入。按用户 2026-12-19 裁定，这些差异（开复用耗时与费用未低于关复用）只记录，不作为验收门槛。

## 3. 盲评与裁定

- 盲评包：`blind/blind_review_packet.json`；随机化映射与种子：`blind/mapping.json`；提示词：`blind/review_prompt.txt`。
- 原始结果：`blind/evaluator_1.json`、`blind/evaluator_2.json`；分歧包：`blind/adjudication_packet.json`；最终裁定：`blind/adjudication.json`（仅 B003，按标志分歧裁定）。
- 两位评分员与第三位裁定者的模型均为会话内子代理自报 `opencode-go-chat/deepseek-v4.1-flash`，不是真人评分。

## 4. 固定材料与工装说明

- 输入冻结：`inputs/` 含 PE02/PE07 第一轮报告与任务记忆快照、冻结资料袋原文、LangGraph 第一轮报告/快照、`frozen_tasks.json`；指纹在 `frozen_inputs.json`。
- 独立出题：`authoring/`（出题子代理自报模型 `opencode-go-chat/deepseek-v4.1-flash`；未读产品实现/工装）；主会话复算见 `expectations_frozen.json`。
- 对照脚本：`p152_b_followup_compare.py`（追问/通道/隔离）、`p152_c_reuse_compare.py`（复用开/关）、`p152_d_blind_prepare.py`（盲评包）、`p152_d2_adjudication_prepare.py`（分歧裁定包）、`p152_e_verify.py`（核验）、`p152_f_manifest.py`（清单）。
- 工装修正（无产品改动）：首次启动复用对照时，参考文件 `plan101_expectations.json` 实际位于 `inputs/inputs/`（准备脚本路径前缀重复），立即报路径错误、未调用模型/未产生费用；修正读取路径后重跑通过，见 `attempt_notes.md`。该参考文件不参与报告/快照冻结输入。
- 复跑提示：`p152_f_manifest.py` 排除临时 `work/` 目录；`work/` 内保留了运行日志和临时任务存储。
