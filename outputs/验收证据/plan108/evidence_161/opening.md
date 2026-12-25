# 计划 108 任务 4 补做证据（evidence_161）

- 日期：2026-12-21
- 背景：用户解除计划 105 收口等待，授权继续开发；任务 4 把追问通道 4 处调用迁到模型网关并补齐 chat.* 用途标签。
- 提交：`5eb817b` (`refactor(plan108): migrate chat model calls to the gateway`)
- 变更文件：`backend/chat/chat.py`、`backend/chat/short_term_memory.py`、3 个相邻测试替身挂接点、`tests/tools/test_purpose_labels.py`。
- 测试：`tests/backend` + chat 相关测试 68 passed、1 既有 PDF 缺库失败；`tests/tools/test_purpose_labels.py` 16 passed；14 道固定追问题 14/14 状态 200、关键短语 14/14、诚实 4/4、编造代理 0（`task4_regression.json`）。
- 说明：`chat.answer` 标签对应无工具分支的空响应重试分支（原产品路径同样被内层空响应重试挡在前面，单测以替身网关验证调用点与事件）；`chat.answer_no_tools` 对应无工具正常回答，`chat.answer_after_tools` 对应工具轮空响应后的普通补全，`chat.short_term_state` 对应短期状态提取。
