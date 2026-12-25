# 计划 116 盲评裁定说明

- 两位评估员各独立评分 20 份匿名报告（分 2 个批次，同一提示词 `blind/review_prompt.txt`；标注“非真人评分（会话内子代理盲评）”）。
- 合并检查：20/20 无漏评，两位总分差超过 1 分的条目数为 0，因此不需要第三位最终裁定；`adjudication_packet.json` 为空。
- 原始批次输出保留在 `blind/evaluator_1_batch_*.json`、`blind/evaluator_2_batch_*.json`；合并文件为 `evaluator_1.json`、`evaluator_2.json`。
