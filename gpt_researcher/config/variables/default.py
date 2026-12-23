from .base import BaseConfig

DEFAULT_CONFIG: BaseConfig = {
    "RETRIEVER": "tavily",
    # plan110：检索器结局状态接入账本；回滚用环境变量 SEARCH_OUTCOME_SIGNAL=legacy。
    "SEARCH_OUTCOME_SIGNAL": "outcome",
    # plan111：抓取结果给所有搜到它的子查询共用；回滚用环境变量 FETCH_SHARING=off。
    "FETCH_SHARING": "on",
    "EMBEDDING": "openai:text-embedding-3-small",
    "SIMILARITY_THRESHOLD": 0.42,
    # 上下文输入预算（token）：安全护栏而非主动质量约束（plan/11 决策 D1），
    # 默认 1M 几乎不触发，真实窗口由模型端兜底。
    "MAX_CONTEXT_TOKENS": 1000000,
    "DEEP_RESEARCH_MAX_CONTEXT_TOKENS": 1000000,
    # 压缩快速路径阈值（字符）与已写内容查重相似度阈值（M3 收编，原散落于环境变量/硬编码）
    "COMPRESSION_THRESHOLD": 8000,
    "WRITTEN_CONTENT_SIMILARITY": 0.5,
    "FAST_LLM": "openai:gpt-5.4-mini",
    "SMART_LLM": "openai:gpt-5.4",  # 支持长回复（2000+ 字）。
    "STRATEGIC_LLM": "openai:gpt-5.4",  # 用于规划的推理模型；可通过 REASONING_EFFORT 权衡速度与深度。
    # 输出 token 上限。对于推理模型（默认的 gpt-5.x 系列），
    # 该值映射为 max_completion_tokens，其中也包含推理 token，
    # 因此在可见输出之外还需要额外留出余量。
    "FAST_TOKEN_LIMIT": 65536,
    # 输出上限放开（2026-11-15 用户指令）：思考型 GLM 的思考与回答共享输出额度，
    # 12000 会被思考吃光导致正文为空（端到端冒烟实测）；ARK 端点实测接受 65536，
    # 200000 会被拒绝（InvalidParameter），故取 65536。
    "SMART_TOKEN_LIMIT": 65536,
    # 规划档同三档一致放开到 65536：思考型模型思考与正文共享输出额度，
    # 8192 会被思考吃满导致正文为空（见 AGENTS.md 第 4 节与计划 101 的实测），
    # 与 ARK 端点实测接受的上限一致（200000 会被拒绝）。
    "STRATEGIC_TOKEN_LIMIT": 65536,
    "BROWSE_CHUNK_MAX_LENGTH": 8192,
    "CURATE_SOURCES": False,
    "SUMMARY_TOKEN_LIMIT": 700,
    "TEMPERATURE": 0.4,
    "USER_AGENT": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36 Edg/119.0.0.0",
    "MAX_SEARCH_RESULTS_PER_QUERY": 5,
    "MEMORY_BACKEND": "local",
    "MEMORY_ENABLED": True,
    # plan/61/62：工作记忆状态机 + 证据台账（只记账、不改答案）；默认开启，
    # 回滚用环境变量 WORKING_MEMORY_LEDGER=false。
    "WORKING_MEMORY_LEDGER": True,
    # plan/63 P1：只对 retrieval_error 做一次有界补查；验收有效，默认开启，
    # 回滚用环境变量 WORKING_MEMORY_RETRY=false（开关只作回滚，不作功能默认）。
    "WORKING_MEMORY_RETRY": True,
    # plan/64 P1.5：no_evidence 的规则型查询变体补查；验收有效，默认开启
    "WORKING_MEMORY_QUERY_VARIANTS": True,
    # plan/65：计划后一次覆盖检查 + 最多 2 条补充子查询
    "WORKING_MEMORY_PLAN_COVERAGE": True,
    # plan/69：报告写完后一次"答了没有"核对 + 报告末尾逐方面声明。
    # plan/75 形状卷 v5 两遍验收全过（悄悄漏答 0），默认开启；
    # 之后开关只作回滚用（环境变量 WORKING_MEMORY_ANSWER_COVERAGE=false）。
    "WORKING_MEMORY_ANSWER_COVERAGE": True,
    # plan/70：印声明之前逐条确认"是不是用户问的事"。校准两轮未过 → 不采纳，
    # 保持默认 false；只作回滚/将来翻案用（环境变量 WORKING_MEMORY_DECLARATION_GATE=true）。
    "WORKING_MEMORY_DECLARATION_GATE": False,
    # plan/95：缺口语义复用（零模型，本地嵌入 + 实体重合）；默认开启，回滚用环境变量 WORKING_MEMORY_LEDGER_SEMANTIC=false。
    "WORKING_MEMORY_LEDGER_SEMANTIC": True,
    # plan/97：弱证据检出（返回来源与查询最大余弦低于阈值记 weak_evidence）；默认开启，回滚用环境变量 WORKING_MEMORY_WEAK_EVIDENCE=false。
    "WORKING_MEMORY_WEAK_EVIDENCE": True,
    # plan/98：有界模型改写（每缺口 1 次、每任务最多 3 个缺口、3 缺口并行、整段 10 秒总时限）；
    # 默认开启，回滚用环境变量 WORKING_MEMORY_LLM_REWRITE=false。
    "WORKING_MEMORY_LLM_REWRITE": True,
    "MEMORY_DB_PATH": "~/.gpt_researcher/episodic.sqlite3",
    "MEMORY_SCOPE": "default",
    # 情景记忆混合检索（plan/17 D4；原开关与阈值不动）
    "MEMORY_QDRANT_URL": "http://127.0.0.1:6333",
    "MEMORY_COLLECTION": "gptr_episodic_v1",
    "MEMORY_VECTOR_SIZE": 1024,
    "MEMORY_RERANK_URL": "http://127.0.0.1:8081",
    # 重排最小原始分数：2026-11-09 全量门槛扫描复测标定为 3.5——证据最低重排分 4.395，
    # 门槛 3.0–4.0 区间指标一致（命中率 94%、无关误召回率 3.3%），3.5 留 0.9 安全余量；
    # 依据：量化评测/11-全量门槛扫描复测-批量判定真实表现-r1-2026-11-08.md；缺失（None）时正式记忆召回禁用
    # 2026-11-16 下调到 2.8：v8 双记忆 Z099/Z123/Z125 的第二证据重排 2.99–3.34，
    # 被 3.5 挡住；配合判定池 12 + 多事实覆盖 + 组合前提核验，双记忆 ≥0.75 77→80/80、
    # 无关误召回 4/80→0/80（报告 48/50/52）。回滚：环境变量设 3.5。
    "MEMORY_RERANK_MIN_SCORE": 2.8,
    # 门控级年份一致性与 LLM 可答性判定（2026-11-07 用户授权补充，作用于重排后交付前）
    "MEMORY_YEAR_GATE": True,
    "MEMORY_LLM_GATE": True,
    # 判定模型：ark-anthropic=云端 Anthropic 协议端点（key 走 ARK_API_KEY）；local=走 FAST_LLM
    "MEMORY_LLM_GATE_PROVIDER": "ark-anthropic",
    "MEMORY_LLM_GATE_MODEL": "glm-5.3-flash",
    # 多记忆返回（plan/19，2026-11-14）：默认开启。交付词元预算 800 时 90 条记忆库的
    # 记忆块词元中位 452（最大 984），两条中位块合计约 900 装不下——大多数查询实际只交付 1 条。
    # 开启后按前 N 条（TOP_K，允许 2–3）+ 更大词元预算交付多条记忆，由回答模型自己合成。
    # 依据：量化评测/37（设计集）+ /38 留出集 v5（双记忆 ≥0.75 17/20，无关误召回 0/24）+
    # /39 留出集 v6（20/20=100%，四条达标线全过）；两轮独立留出验证全过后默认开启（2026-11-14 用户确认）。
    # 回滚：环境变量设 MEMORY_MULTI_RETURN=false 即回单条交付。
    "MEMORY_MULTI_RETURN": True,
    "MEMORY_MULTI_RETURN_TOP_K": 3,
    "MEMORY_MULTI_RETURN_TOKEN_BUDGET": 2000,
    # 选择器（plan/22）：判定空返回的相关查询兜底。默认关闭——探针实测（量化评测冻结集 v6，
    # p44_c）：平衡版提示词对无关查询 24/24 正确拒、但对判定空返回查询只救回 5/8（预注册判据
    # ≥6/8 未过），按预注册回退；评测链路的"空返回 0/56"依赖数据集标签（只救相关查询），
    # 产品无此先验。代码与探针数据留档，启用前须新一轮预注册验证。
    "MEMORY_SELECTOR_ENABLED": False,
    # 部分查询受控兜底（plan/30）：判定真实跑过且全拒、未被组合核验拒绝、查询属于部分型时，
    # 开选择器 5 遍多数票，只交付选中的 1 条；无多数/失败保持空返回。
    # 2026-11-19 预注册判据未全过（L2 误救 1/4、答案 2/4≥0.75、选择器 p95 18.8s），保持 false。
    # 回滚/实验：MEMORY_PARTIAL_FALLBACK=true 可开启。
    "MEMORY_PARTIAL_FALLBACK": False,
    # 判定超时/接口异常策略（plan/31）：True = 判定失败即空返回（不再整池放行）；
    # 解析失败仍走旧 fail-open。2026-11-19 起默认 True（Q25 超时曾 fail-open 交付
    # 3 条不相关记忆）；回滚：环境变量设 MEMORY_JUDGE_FAIL_CLOSED=false。
    "MEMORY_JUDGE_FAIL_CLOSED": True,
    # 判定遍数（plan/23）：1 = 现状单次判定；3 = 三遍并发多数票（候选在 ≥2 遍被放行才放行，
    # 压单次思考型判定的查询级波动 ~5.4%）。延迟 ≈ 单遍（并发），成本 3 倍。
    # 采纳依据见 plan/23 执行记录；默认 1，多数票实验达标后改 3。
    "MEMORY_JUDGE_PASSES": 1,
    # 两阶段覆盖（报告 52）：双事实查询在完整判定池（12 条）上补覆盖，只加不减。
    # 回滚：环境变量设 MEMORY_MULTIFACT_COVERAGE=false。
    "MEMORY_MULTIFACT_COVERAGE": True,
    # 组合前提核验（报告 46/50）：关系型查询若没有候选覆盖两条腿，整题拒绝，
    # 压 L2 跨主题误召回（4/80→0/80）。回滚：MEMORY_COMBINATION_CHECK=false。
    "MEMORY_COMBINATION_CHECK": True,
    "TOTAL_WORDS": 1200,
    "REPORT_FORMAT": "APA",
    "MAX_ITERATIONS": 3,
    "AGENT_ROLE": None,
    # plan116 阶段二 A：默认不再调用模型选角色，直接用默认角色文字；回滚用 ROLE_SELECTION=on。
    "ROLE_SELECTION": "off",
    "SCRAPER": "bs",
    "SCRAPER_AUTO_INSTALL": False,
    "MAX_SCRAPER_WORKERS": 15,
    "SCRAPER_RATE_LIMIT_DELAY": 0.0,  # 抓取请求之间的最小间隔秒数（0 = 不限流，适用于 API 限流场景）
    "MAX_SUBTOPICS": 3,
    "LANGUAGE": "chinese",
    "REPORT_SOURCE": "web",
    "DOC_PATH": "./my-docs",
    "PROMPT_FAMILY": "default",
    "LLM_KWARGS": {},
    "EMBEDDING_KWARGS": {},
    "VERBOSE": False,
    # 深度研究相关设置
    "DEEP_RESEARCH_BREADTH": 3,
    "DEEP_RESEARCH_DEPTH": 2,
    "DEEP_RESEARCH_CONCURRENCY": 4,
    # plan113：子查询并发上限；0 表示不限制，回滚可设 1 逐个执行。
    "MAX_SUB_QUERY_CONCURRENCY": 8,
    # plan118：多智能体章节并行上限；0 表示不限制。
    "MAX_PARALLEL_SECTIONS": 4,
    # plan114：研究流程前后的并行化整包开关；设 off 回到依次执行。
    "RESEARCH_PARALLEL": "on",
    # plan115：规划合并为一次调用；回滚用环境变量 PLAN_MERGED_CALL=false。
    "PLAN_MERGED_CALL": True,
    # plan117：答案缺口闭环；开发期默认 false，验收前按计划切 true。
    "ANSWER_GAP_CLOSURE": True,
    
    # MCP 检索器相关设置
    "MCP_SERVERS": [],  # 预定义的 MCP 服务器配置列表
    "MCP_AUTO_TOOL_SELECTION": True,  # 是否为查询自动选择最合适的工具
    "MCP_ALLOWED_ROOT_PATHS": [],  # 本地文件访问允许的根路径列表
    "MCP_STRATEGY": "fast",  # MCP 执行策略："fast"、"deep"、"disabled"
    "REASONING_EFFORT": "medium",
    
    # 图片生成设置（可选——需要 GOOGLE_API_KEY）
    # 免费档模型：gemini-2.5-flash-image、gemini-2.0-flash-exp-image-generation
    # 付费档模型：imagen-4.0-generate-001、imagen-4.0-fast-generate-001
    "IMAGE_GENERATION_MODEL": "models/gemini-2.5-flash-image",
    "IMAGE_GENERATION_MAX_IMAGES": 3,  # 每份报告最多生成的图片数量
    "IMAGE_GENERATION_ENABLED": False,  # 内联图片生成的总开关
    "IMAGE_GENERATION_STYLE": "dark",  # 图片风格："dark"（匹配应用主题）、"light" 或 "auto"
    "IMAGE_GENERATION_PROVIDER": "google",  # 图片提供商："google" 或 "modelslab"
}
