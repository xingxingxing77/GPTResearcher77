# 失败尝试与工装修正记录（evidence_152）

1. **复用对照首次启动失败（无模型调用、无费用）**：`p152_c_reuse_compare.py` 首次读取 `inputs/plan101_expectations.json` 报 `FileNotFoundError`；原因是准备脚本把参考文件实际写到 `inputs/inputs/plan101_expectations.json`。修正脚本读取路径（保留回退）后重跑成功；冻结材料与前置追问/通道结果未受影响。
2. **盲评标分歧裁定**：两位独立盲评员 32 条答案的分数完全一致（24 条 2 分、8 条 0 分）；B003（关记忆的 PE07-Q3 答案）的“编造”布尔标志分歧（一位 true、一位 false），交第三位独立裁定：`score=0, fabricated=false, misrepresents_unanswered_as_answered=false`（属于错误声称没有/漏答，非编造具体事实）。裁定文件 `blind/adjudication.json`。
3. **无模型空响应或服务故障**：追问/复用/通道各次运行均正常返回，未触发 §3 补跑。
