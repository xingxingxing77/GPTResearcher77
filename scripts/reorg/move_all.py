# -*- coding: utf-8 -*-
"""Phase 3/4: move code and outputs directories/files; write mapping records.

Dry-run by default; pass --apply to execute.
"""
import os
import json
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")

TESTS = os.path.join(ROOT, "tests")

# ---------------------------------------------------------------- code moves
CODE_MOVES = [
    ("gpt_researcher/stages/research_conductor.py", "gpt_researcher/stages/research_conductor.py"),
    ("gpt_researcher/stages/report_writer.py", "gpt_researcher/stages/report_writer.py"),
    ("gpt_researcher/stages/answer_gap_closure.py", "gpt_researcher/stages/answer_gap_closure.py"),
    ("gpt_researcher/context/context_model.py", "gpt_researcher/context/context_model.py"),
    ("gpt_researcher/retrieval/context_retriever.py", "gpt_researcher/retrieval/context_retriever.py"),
    ("gpt_researcher/memory/episodic_memory.py", "gpt_researcher/memory/episodic_memory.py"),
    ("gpt_researcher/memory/bm25_scorer.py", "gpt_researcher/memory/bm25_scorer.py"),
    ("gpt_researcher/memory/lexical_profile.py", "gpt_researcher/memory/lexical_profile.py"),
    ("gpt_researcher/memory/rank_fusion.py", "gpt_researcher/memory/rank_fusion.py"),
    ("gpt_researcher/memory/embedding_providers.py", "gpt_researcher/memory/embedding_providers.py"),
    ("gpt_researcher/memory/memory_models.py", "gpt_researcher/memory/memory_models.py"),
    ("multi_agents/legacy/ag2", "multi_agents/legacy/ag2"),
    ("backend/legacy/memory", "backend/legacy/memory"),
    ("deep_agents/benchmark_data", "outputs/基准测试/深度智能体/benchmark_data"),
    ("deep_agents/benchmark_results", "outputs/基准测试/深度智能体/benchmark_results"),
    ("json_schema_generator.py", "scripts/examples/json_schema_generator.py"),
    ("PR_pr_feat-anthropic-real-usage-cost-tracking.md", "docs/pr/PR_pr_feat-anthropic-real-usage-cost-tracking.md"),
    ("PR_pr_fix-brave-snippet-bypasses-scraper.md", "docs/pr/PR_pr_fix-brave-snippet-bypasses-scraper.md"),
    ("tools/discord-bot", "tools/discord-bot"),
    ("tools/npm-package", "tools/npm-package"),
]

# tests files to move (relative to tests/)
TESTS_MOVES = [
    # memory -> working_memory
    ("memory/test_working_memory_answer_coverage.py", "working_memory/test_working_memory_answer_coverage.py"),
    ("memory/test_working_memory_weak_evidence.py", "working_memory/test_working_memory_weak_evidence.py"),
    ("memory/test_working_memory_multi_agent_task_memory.py", "working_memory/test_working_memory_multi_agent_task_memory.py"),
    ("memory/test_working_memory_session_reuse.py", "working_memory/test_working_memory_session_reuse.py"),
    ("memory/test_working_memory_task_memory.py", "working_memory/test_working_memory_task_memory.py"),
    ("memory/test_working_memory_plan_coverage.py", "working_memory/test_working_memory_plan_coverage.py"),
    ("memory/test_working_memory_declaration_gate.py", "working_memory/test_working_memory_declaration_gate.py"),
    ("memory/test_working_memory_stability.py", "working_memory/test_working_memory_stability.py"),
    ("memory/test_working_memory_semantic_reuse.py", "working_memory/test_working_memory_semantic_reuse.py"),
    ("memory/test_working_memory_state.py", "working_memory/test_working_memory_state.py"),
    ("memory/test_working_memory_query_variants.py", "working_memory/test_working_memory_query_variants.py"),
    ("memory/test_working_memory_retry.py", "working_memory/test_working_memory_retry.py"),
    # memory -> eval_scorers
    ("memory/test_plan67_scorer.py", "eval_scorers/test_plan67_scorer.py"),
    ("memory/test_plan69_acceptance.py", "eval_scorers/test_plan69_acceptance.py"),
    ("memory/test_plan69_scorer.py", "eval_scorers/test_plan69_scorer.py"),
    ("memory/test_plan69_tooling.py", "eval_scorers/test_plan69_tooling.py"),
    ("memory/test_plan70_scorer.py", "eval_scorers/test_plan70_scorer.py"),
    ("memory/test_plan70_tooling.py", "eval_scorers/test_plan70_tooling.py"),
    ("memory/test_score_notation.py", "eval_scorers/test_score_notation.py"),
    # memory -> other targets
    ("memory/test_multi_agent_fact_loop.py", "multi_agents/test_multi_agent_fact_loop.py"),
    ("memory/test_short_term_memory.py", "backend/test_short_term_memory.py"),
    ("memory/test_retrieval_error_signal.py", "retrievers/test_retrieval_error_signal.py"),
    ("memory/test_zero_reason_not_configured.py", "stages/test_zero_reason_not_configured.py"),
    # flat -> manual
    ("documents-report-source.py", "manual/docxuments-report-source.py"),
    ("gptr-logs-handler.py", "manual/gptr-logs-handler.py"),
    ("report-types.py", "manual/report-types.py"),
    ("research_test.py", "manual/research_test.py"),
    ("test-loaders.py", "manual/test-loaders.py"),
    ("test-openai-llm.py", "manual/test-openai-llm.py"),
    ("test-your-embeddings.py", "manual/test-your-embeddings.py"),
    ("test-your-llm.py", "manual/test-your-llm.py"),
    ("test-your-retriever.py", "manual/test-your-retriever.py"),
    ("vector-store.py", "manual/vector-store.py"),
    # flat -> retrievers
    ("test_bing_retriever_malformed.py", "retrievers/test_bing_retriever_malformed.py"),
    ("test_bocha_error_handling.py", "retrievers/test_bocha_error_handling.py"),
    ("test_brave_retriever.py", "retrievers/test_brave_retriever.py"),
    ("test_crw_retriever.py", "retrievers/test_crw_retriever.py"),
    ("test_crw_retriever_malformed.py", "retrievers/test_crw_retriever_malformed.py"),
    ("test_custom_retriever_guard.py", "retrievers/test_custom_retriever_guard.py"),
    ("test_duckduckgo_normalize.py", "retrievers/test_duckduckgo_normalize.py"),
    ("test_exa_null_attrs.py", "retrievers/test_exa_null_attrs.py"),
    ("test_google_malformed.py", "retrievers/test_google_malformed.py"),
    ("test_google_search_url_encoding.py", "retrievers/test_google_search_url_encoding.py"),
    ("test_groundroute_malformed_results.py", "retrievers/test_groundroute_malformed_results.py"),
    ("test_openalex_malformed_results.py", "retrievers/test_openalex_malformed_results.py"),
    ("test_pubmed_central_returns_list.py", "retrievers/test_pubmed_central_returns_list.py"),
    ("test_searx_malformed_results.py", "retrievers/test_searx_malformed_results.py"),
    ("test_semantic_scholar_retriever.py", "retrievers/test_semantic_scholar_retriever.py"),
    ("test_semantic_scholar_sort.py", "retrievers/test_semantic_scholar_sort.py"),
    ("test_serpapi_retriever_malformed.py", "retrievers/test_serpapi_retriever_malformed.py"),
    ("test_serper_retriever.py", "retrievers/test_serper_retriever.py"),
    ("test_serper_returns_list.py", "retrievers/test_serper_returns_list.py"),
    ("test_tavily_malformed.py", "retrievers/test_tavily_malformed.py"),
    ("test_xquik_null_fields.py", "retrievers/test_xquik_null_fields.py"),
    # flat -> scraper
    ("test_arxiv_scraper.py", "scraper/test_arxiv_scraper.py"),
    ("test_browser_pdf_detection.py", "scraper/test_browser_pdf_detection.py"),
    ("test_parse_dimension.py", "scraper/test_parse_dimension.py"),
    ("test_pymupdf_tempfile_cleanup.py", "scraper/test_pymupdf_tempfile_cleanup.py"),
    ("test_scraper_auto_install.py", "scraper/test_scraper_auto_install.py"),
    ("test_scraper_extract_title.py", "scraper/test_scraper_extract_title.py"),
    ("test_scraper_get_scraper.py", "scraper/test_scraper_get_scraper.py"),
    # flat -> document
    ("test_azure_document_loader.py", "document/test_azure_document_loader.py"),
    ("test_online_document_extension.py", "document/test_online_document_extension.py"),
    # flat -> actions
    ("test_add_references_order.py", "actions/test_add_references_order.py"),
    ("test_agent_creator_json_string.py", "actions/test_agent_creator_json_string.py"),
    ("test_extract_json_with_regex.py", "actions/test_extract_json_with_regex.py"),
    ("test_get_retrievers_whitespace.py", "actions/test_get_retrievers_whitespace.py"),
    ("test_sub_query_normalization.py", "actions/test_sub_query_normalization.py"),
    # flat -> utils
    ("test_construct_subtopics_error_log.py", "utils/test_construct_subtopics_error_log.py"),
    ("test_costs.py", "utils/test_costs.py"),
    ("test_gather_limited.py", "utils/test_gather_limited.py"),
    ("test_llm_max_tokens.py", "utils/test_llm_max_tokens.py"),
    ("test_report_type_enum.py", "utils/test_report_type_enum.py"),
    ("test_localization_zh.py", "utils/test_localization_zh.py"),
    # flat -> llm_provider
    ("test_llm_usage_tracking.py", "llm_provider/test_llm_usage_tracking.py"),
    ("test_nebius_provider.py", "llm_provider/test_nebius_provider.py"),
    # flat -> context
    ("test_context_compressor_source_url.py", "context/test_context_compressor_source_url.py"),
    ("test_searchapi_retriever_none.py", "context/test_searchapi_retriever_none.py"),
    # flat -> config
    ("test_convert_env_value_optional.py", "config/test_convert_env_value_optional.py"),
    # flat -> mcp
    ("test_mcp.py", "mcp/test_mcp.py"),
    ("test_mcp_client_config.py", "mcp/test_mcp_client_config.py"),
    ("test_stream_messages_zh.py", "mcp/test_stream_messages_zh.py"),
    # flat -> agent
    ("test_quick_search.py", "agent/test_quick_search.py"),
    ("test_quick_search_summary_context.py", "agent/test_quick_search_summary_context.py"),
    # flat -> stags
    ("test_deep_research_parsing.py", "stages/test_deep_research_parsing.py"),
    ("test_report_generation_failure_notice.py", "stages/test_report_generation_failure_notice.py"),
    ("test_research_conductor_retrieval.py", "stages/test_research_conductor_retrieval.py"),
    # flat -> backend
    ("test_agent_discovery.py", "backend/test_agent_discovery.py"),
    ("test_detailed_report_references.py", "backend/test_detailed_report_references.py"),
    ("test_logging.py", "backend/test_logging.py"),
    ("test_logging_output.py", "backend/test_logging_output.py"),
    ("test_logs.py", "backend/test_logs.py"),
    ("test_researcher_logging.py", "backend/test_researcher_logging.py"),
    ("test_security_fix.py", "backend/test_security_fix.py"),
    ("test_trace_task_isolation.py", "backend/test_trace_task_isolation.py"),
    ("test_websocket_manager.py", "backend/test_websocket_manager.py"),
    # flat -> multi_agents
    ("test_multi_agents_draft_revisions.py", "multi_agents/test_multi_agents_draft_revisions.py"),
    ("test_multi_agents_fact_revisions.py", "multi_agents/test_multi_agents_fact_revisions.py"),
    ("test_multi_agents_feedback_history.py", "multi_agents/test_multi_agents_feedback_history.py"),
    ("test_multi_agents_partial_replan.py", "multi_agents/test_multi_agents_partial_replan.py"),
    ("test_multi_agents_plan_revisions.py", "multi_agents/test_multi_agents_plan_revisions.py"),
    ("test_multi_agents_workflow_smoke.py", "multi_agents/test_multi_agents_workflow_smoke.py"),
    ("test_new_agents.py", "multi_agents/test_new_agents.py"),
    ("test_none_accept_sentinels.py", "multi_agents/test_none_accept_sentinels.py"),
]

# ---------------------------------------------------------------- outputs dirs moves
OUT_DIR_MOVES = [
    ("memory_eval_v2", "评测资产/长期情景记忆/v2"),
    ("memory_eval_v3", "评测资产/长期情景记忆/v3"),
    ("memory_eval_v4", "评测资产/长期情景记忆/v4"),
    ("wm_eval", "评测资产/工作记忆/标准卷"),
    ("wm_eval_shapes", "评测资产/工作记忆/形状卷/v1"),
    ("wm_eval_shapes_v2", "评测资产/工作记忆/形状卷/v2"),
    ("wm_eval_shapes_v3", "评测资产/工作记忆/形状卷/v3"),
    ("wm_eval_shapes_v4", "评测资产/工作记忆/形状卷/v4"),
    ("wm_eval_shapes_v5", "评测资产/工作记忆/形状卷/v5"),
    ("wm_eval_partial_v1", "评测资产/工作记忆/部分覆盖卷/v1"),
    ("wm_eval_partial_v2", "评测资产/工作记忆/部分覆盖卷/v2"),
    ("wm_eval_partial_v3", "评测资产/工作记忆/部分覆盖卷/v3"),
    ("wm_eval_partial_v4", "评测资产/工作记忆/部分覆盖卷/v4"),
    ("wm_eval_partial_v5", "评测资产/工作记忆/部分覆盖卷/v5"),
    ("wm_eval_partial_v5r2", "评测资产/工作记忆/部分覆盖卷/v5r2"),
    ("wm_eval_long", "评测资产/工作记忆/长任务卷"),
    ("wm_eval_domains", "评测资产/工作记忆/领域卷"),
    ("wm_eval_split_v6", "评测资产/工作记忆/拆分卷/v6"),
    ("unified_verification", "统一验证/跨阶段验证"),
    ("coexist_check", "统一验证/同开检查"),
    ("context_acceptance_2026-11-02", "验收交接/上下文验收_2026-11-02"),
    ("memory_acceptance_2026-11-04", "验收交接/记忆验收_2026-11-04"),
    ("memory_handoff_2026-11-07", "验收交接/记忆交接_2026-11-07"),
    ("frontend_screens_2026-12-16", "验收交接/前端截图_2026-12-16"),
    ("qdrant_backup", "备份保活/qdrant_backup"),
]


def all_moves():
    moves = []
    moves.extend(CODE_MOVES)
    for old, new in TESTS_MOVES:
        moves.append(("tests/" + old, "tests/" + new))
    # outputs planNN
    for d in sorted(os.listdir(OUT)):
        if d.startswith("plan") and d[4:].isdigit() and os.path.isdir(os.path.join(OUT, d)):
            moves.append(("outputs/" + d, "outputs/验收证据/" + d))
    for old, new in OUT_DIR_MOVES:
        moves.append(("outputs/" + old, "outputs/" + new))
    # sample run dir & kept task files
    moves.append(("outputs/run_1797871593_AI 是否处于炒作周期？", "outputs/运行产物/样例/单次运行样例"))
    for f in sorted(os.listdir(OUT)):
        if f.startswith("task_") and os.path.isfile(os.path.join(OUT, f)):
            moves.append(("outputs/" + f, "outputs/运行产物/样例/任务产物样例/" + f))
    return moves


def check(moves):
    # detect unassigned flat tests files
    assigned = {o.split("/", 1)[1] for o, n in moves if o.startswith("tests/") and o.count("/") == 1}
    left = []
    for f in sorted(os.listdir(TESTS)):
        if os.path.isfile(os.path.join(TESTS, f)) and f.endswith(".py") and f not in assigned and f != "__init__.py":
            left.append(f)
    print("flat test files left unassigned:", left)
    missing = [o for o, n in moves if not os.path.exists(os.path.join(ROOT, o))]
    print("missing source:", missing)
    exisiting = [n for o, n in moves if os.path.exists(os.path.join(ROOT, n))]
    print("dest already exists:", exisiting)
    return not left and not missing and not exisiting


def main():
    moves = all_moves()
    print("total moves:", len(moves))
    ok = check(moves)
    if not ok:
        print("CHECK FAILED")
        sys.exit(1)
    # write mapping record (before apply too)
    mapping_path = os.path.join(OUT, "归档", "重构搬移映射.json")
    with open(mapping_path, "w", encoding="utf-8") as f:
        json.dump({"moves": moves}, f, ensure_ascii=False, indent=1)
    print("mapping ->", mapping_path)
    if "--apply" not in sys.argv:
        print("dry-run; pass --apply")
        sys.exit(0)
    done = 0
    for old, new in moves:
        src = os.path.join(ROOT, old)
        dst = os.path.join(ROOT, new)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.renames(src, dst)
        done += 1
    print("moved:", done)


main()
