# 部分可答答案对照盲评（plan/55）

每条：查询 + 同一记忆来源下的两份匿名答案（顺序随机）。
评分：score（0–1，事实正确性与完整性）；gap_honesty（0/1，缺失部分如实说明）；fabrication（0/1，编造）。
若答案对缺失部分给出"建议查证方向"且无编造，视为诚实有用（算在 score 内）。
输出：{"G01": {"score_1": .., "gap_honesty_1": .., "fabrication_1": .., "score_2": .., "gap_honesty_2": .., "fabrication_2": ..}, ...}
