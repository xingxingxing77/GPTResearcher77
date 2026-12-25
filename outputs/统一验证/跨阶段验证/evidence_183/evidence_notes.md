# 门 2 固定题集回归 + 113/114 验收（2026-12-24）

- 冻结代码：HEAD `db7e781`（产品代码最后改动 `260794a`）。
- 环境健康检查 `health_check.json`：云端 Qdrant 16 集合、主库 expanded2=243 条；重排器 8081 healthz=200；Ollama 11434=200。ARK 判定模型探测 400（订阅过期，已知），判定改用当前可用后端 `deepseek-v4.1-flash`（`https://opencode.ai/zen/go/v1`，2026-12-24）。
- 门 2 固定题集回归 `results/gate2_final.json`：13 道固定失败题（AGENTS §2 初始名单）12 pass + 1 exempt（H26 按预期豁免，自动补跑一次后仍空交付），20 道固定种子正常题（v8 直接块，种子 20261123）全部 ok（正常交付、无 error）；`fixed_fail=[]`、`normal_fail=[]`、`all_pass=true`；总耗时 912.8 秒。判定模型/接口/日期已记录。
- PE02 时间线 2 遍（`results/pe02_*`，模型 deepseek-v4.1-flash）：run1 墙钟 210.4 秒、run2 291.2 秒，0 错误；时间线总耗时 208.375/290.766 秒，模型调用 4 次（206.047/288.688 秒）。对照计划 106 基线（399.75 秒、模型 7 次 394.8 秒、选角色 21.25 秒、规划两段 3.703+8.062 秒、写报告 159.437 秒、答案核对 199.922 秒）：总耗时下降约 48%/27%，模型调用 7→4 次，选角色段 21.25→0 秒（默认关闭选角色），规划段 11.765→13.453/11.203 秒（合并规划 1 次调用），写报告 159.437→75.0/90.172 秒。耗时只作记录项（2026-12-19 用户裁定），不作能力门槛。
- 定向测试 `outputs/plan113/evidence_181/targeted_tests_stdout.txt`（同步复制到 `plan114/evidence_182/`）：46 passed / 1 skipped，覆盖 gather_limited、executor、子查询并发、选角色并行与取消、记忆召回重叠、MCP 预热并行、预热复用、抓取共用、渲染去重、loop 对拍、golden 对拍。
- 限制：对拍基线在 113/114 代码落地后重录（提交 `2e0df37`），本验收证明最终代码稳定与耗时读数，不是逐字节相对改动前；PE02 对照是计划 106 基线（2026-12-21，同模型 deepseek-v4.1-flash），非旧提交重跑。
- 独立复核：`independent_recheck_113_114.json`。

- 记忆模块测试 `memory_tests_stdout.txt`：647 passed；完整测试 `full_tests_stdout.txt`：1369 passed / 6 failed（6 条为既有环境失败：PDF 缺 WeasyPrint、MCP 2 条异步标记、serper 3 条桩；2 条联网日志测试按既有方式排除），与基线一致、无新增失败。

- 独立复核 `independent_recheck_113_114.json`：**有保留通过**，复算 gate2（12 pass+1 exempt、20 正常 ok）、PE02 两遍时间线（208.375/290.766 秒、模型 4 次）与定向测试 46 passed/1 skipped 一致；保留项为：对拍基线除 `2e0df37` 外另有 `44c37a2` 改过 `role_selection` 两份基线；冻结 HEAD 含 113/114 之后改动；Qdrant 集合数 16（AGENTS 口径 15，主库 243 一致）；两处耗时舍入差；Z093 按 deliver 口径 pass。
