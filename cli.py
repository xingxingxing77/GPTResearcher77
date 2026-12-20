"""
为 GPTResearcher 类提供命令行界面。

Usage:

```shell
python cli.py "<query>" --report_type <report_type> --tone <tone> --query_domains <foo.com,bar.com>
```

"""
import argparse
import asyncio
import re
from argparse import RawTextHelpFormatter
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from backend.report_type import DetailedReport
from backend.utils import write_md_to_pdf, write_md_to_word
from gpt_researcher import GPTResearcher
from gpt_researcher.utils.enum import ReportSource, ReportType, Tone
from gpt_researcher.utils.llm import create_chat_completion
from gpt_researcher.utils.logging_config import setup_research_logging

# =============================================================================
# 命令行接口
# =============================================================================

cli = argparse.ArgumentParser(
    description="Generate a research report.",
    # 允许在帮助信息中使用换行
    formatter_class=RawTextHelpFormatter)

# =====================================
# 参数：查询
# =====================================

cli.add_argument(
    # 第 0 个位置参数
    "query",
    type=str,
    help="The query to conduct research on.")

# =====================================
# 参数：报告类型
# =====================================

# CLI 没有多智能体分支，因此不把 multi_agents 列为可选值
choices = [rt.value for rt in ReportType if rt is not ReportType.MultiAgents]

report_type_descriptions = {
    ReportType.ResearchReport.value: "Summary - Short and fast (~2 min)",
    ReportType.DetailedReport.value: "Detailed - In depth and longer (~5 min)",
    ReportType.ResourceReport.value: "",
    ReportType.OutlineReport.value: "",
    ReportType.CustomReport.value: "",
    ReportType.SubtopicReport.value: "",
    ReportType.DeepResearch.value: "Deep Research"
}

cli.add_argument(
    "--report_type",
    type=str,
    help="The type of report to generate. Options:\n" + "\n".join(
        f"  {choice}: {report_type_descriptions[choice]}" for choice in choices
    ),
    # 将 ReportType 反序列化为字符串列表：
    choices=choices,
    required=True)

# =====================================
# 参数：语气
# =====================================

cli.add_argument(
    "--tone",
    type=str,
    help="The tone of the report (optional).",
    choices=["objective", "formal", "analytical", "persuasive", "informative",
            "explanatory", "descriptive", "critical", "comparative", "speculative",
            "reflective", "narrative", "humorous", "optimistic", "pessimistic"],
    default="objective"
)

# =====================================
# 参数：编码
# =====================================

cli.add_argument(
    "--encoding",
    type=str,
    help="The encoding to use for the output file (default: utf-8).",
    default="utf-8"
)

# =====================================
# 参数：限定域名
# =====================================

cli.add_argument(
    "--query_domains",
    type=str,
    help="A comma-separated list of domains to search for the query.",
    default=""
)

# =====================================
# 参数：报告来源
# =====================================

cli.add_argument(
    "--report_source",
    type=str,
    help="The source of information for the report.",
    choices=["web", "local", "hybrid", "azure", "langchain_documents",
             "langchain_vectorstore", "static"],
    default="web"
)

# =====================================
# 参数：输出格式开关
# =====================================

cli.add_argument(
    "--no-pdf",
    action="store_true",
    help="Skip PDF generation (generate markdown and DOCX only)."
)

cli.add_argument(
    "--no-docx",
    action="store_true",
    help="Skip DOCX generation (generate markdown and PDF only)."
)

# =============================================================================
# 输出辅助：基于 LLM 的文件名 + 清理 + YAML frontmatter
# =============================================================================

# 在 Windows 与 *nix 下文件名非法的字符。
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_filename(name: str, max_len: int = 60) -> str:
    """将任意字符串转换为安全的文件名主体。

    - 去除 Windows/Linux 文件系统中非法的字符。
    - 将连续空白折叠为单个下划线。
    - 去掉首尾的点和空格（Windows 会拒绝）。
    - 截断到 ``max_len`` 个字符（按 Unicode 码点计数，
      因此 CJK 字符计为 1）。
    """
    cleaned = _INVALID_FILENAME_CHARS.sub("", name).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = cleaned.strip("._ ")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("._ ")
    return cleaned or "untitled"


async def _generate_task_title(
    query: str,
    report: str,
    researcher: GPTResearcher | None,
) -> str:
    """让已配置的 fast LLM 为报告生成一个简洁标题。

    标题会作为文件名主体，因此保持简短（<= 20 字符）且不含标点。
    若 LLM 调用因任何原因失败，则回退到原始查询，确保整体流程不中断。
    """
    # 只保留报告的简短预览，以限制提示词体积。
    report_preview = (report or "")[:600]
    prompt = (
        "You are a librarian. Produce a concise title (at most 20 characters, "
        "same language as the user's query) for the following research report. "
        "The title will be used as a filename, so:\n"
        "  - do not wrap it in quotes, brackets or punctuation\n"
        "  - do not add any prefix, suffix or explanation\n"
        "  - output the title on a single line, nothing else\n\n"
        f"[User query]\n{query}\n\n"
        f"[Report preview]\n{report_preview}\n\n"
        "Title:"
    )

    try:
        cfg = researcher.cfg if researcher else None
        title = await create_chat_completion(
            model=(cfg.fast_llm_model if cfg else None),
            llm_provider=(cfg.fast_llm_provider if cfg else None),
            messages=[
                {"role": "system", "content": "You output only a short title, nothing else."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=64,
            llm_kwargs=(cfg.llm_kwargs if cfg else None),
            cost_callback=(researcher.add_costs if researcher else None),
        )
        # LLM 有时会给输出加引号或尾部空白。
        title = title.strip().strip('"').strip("'").strip("《》").splitlines()[0].strip()
        return title or query
    except Exception as e:
        print(f"警告：LLM 标题生成失败（{e}）；回退到查询原文。")
        return query


def _build_frontmatter(
    task_id: str,
    title: str,
    args: argparse.Namespace,
    researcher: GPTResearcher | None,
) -> str:
    """构造加在 markdown 报告前的 YAML frontmatter 块。

    字段：task_id、title、query、report_type、report_source、tone、
    query_domains（非空时）、created_at、sources_count、total_cost_usd。
    """
    def _yaml_quote(v: str) -> str:
        # 双引号 YAML 字符串，需转义反斜杠与引号。
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

    query_domains = [d for d in (args.query_domains.split(",") if args.query_domains else []) if d]
    sources_count = len(researcher.visited_urls) if researcher else 0
    total_cost = round(researcher.get_costs(), 6) if researcher else 0.0

    lines = [
        "---",
        f"task_id: {_yaml_quote(task_id)}",
        f"title: {_yaml_quote(title)}",
        f"query: {_yaml_quote(args.query)}",
        f"report_type: {_yaml_quote(args.report_type)}",
        f"report_source: {_yaml_quote(args.report_source)}",
        f"tone: {_yaml_quote(args.tone)}",
    ]
    if query_domains:
        lines.append("query_domains:")
        lines.extend(f"  - {_yaml_quote(d)}" for d in query_domains)
    lines.append(f"created_at: {_yaml_quote(datetime.now().isoformat(timespec='seconds'))}")
    lines.append(f"sources_count: {sources_count}")
    lines.append(f"total_cost_usd: {total_cost}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


def _resolve_unique_path(output_dir: Path, stem: str, ext: str = ".md") -> Path:
    """返回 ``output_dir/stem.ext``；重名时追加 ``_2``、``_3``……"""
    candidate = output_dir / f"{stem}{ext}"
    if not candidate.exists():
        return candidate
    i = 2
    while True:
        candidate = output_dir / f"{stem}_{i}{ext}"
        if not candidate.exists():
            return candidate
        i += 1


# =============================================================================
# 主流程
# =============================================================================

async def main(args):
    """
    针对给定查询执行研究、生成报告，
    并作为 markdown 文件写入输出目录。
    """
    setup_research_logging()
    query_domains = args.query_domains.split(",") if args.query_domains else []
    try:
        await _run_cli(args, query_domains)
    finally:
        from gpt_researcher.utils.logging_config import flush_process_bus, get_json_handler
        handler = get_json_handler()
        if handler is not None:
            handler.flush()
        flush_process_bus()


async def _run_cli(args, query_domains):
    researcher: GPTResearcher | None = None

    if args.report_type == 'detailed_report':
        detailed_report = DetailedReport(
            query=args.query,
            query_domains=query_domains,
            report_type="research_report",
            report_source="web_search",
        )

        report = await detailed_report.run()
        # DetailedReport 内部自带 GPTResearcher；复用它以便获取
        # sources_count / total_cost，并复用 fast LLM 生成标题。
        researcher = getattr(detailed_report, "gpt_researcher", None)
    else:
        # 将简单关键字转换为完整的 Tone 枚举值
        tone_map = {
            "objective": Tone.Objective,
            "formal": Tone.Formal,
            "analytical": Tone.Analytical,
            "persuasive": Tone.Persuasive,
            "informative": Tone.Informative,
            "explanatory": Tone.Explanatory,
            "descriptive": Tone.Descriptive,
            "critical": Tone.Critical,
            "comparative": Tone.Comparative,
            "speculative": Tone.Speculative,
            "reflective": Tone.Reflective,
            "narrative": Tone.Narrative,
            "humorous": Tone.Humorous,
            "optimistic": Tone.Optimistic,
            "pessimistic": Tone.Pessimistic
        }

        researcher = GPTResearcher(
            query=args.query,
            query_domains=query_domains,
            report_type=args.report_type,
            report_source=args.report_source,
            tone=tone_map[args.tone],
            encoding=args.encoding
        )

        await researcher.conduct_research()

        report = await researcher.write_report()

    # ------------------------------------------------------------------
    # 写入报告：LLM 生成的标题 -> 安全文件名主体，
    # 并在前面加上描述本次运行的 YAML frontmatter 块。
    # ------------------------------------------------------------------
    task_id = str(uuid4())

    raw_title = await _generate_task_title(args.query, report, researcher)
    safe_stem = _sanitize_filename(raw_title)
    print(f"Task title: {raw_title}  ->  filename stem: {safe_stem}")

    frontmatter = _build_frontmatter(task_id, raw_title, args, researcher)
    final_markdown = frontmatter + report

    output_dir = Path("outputs")
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = _resolve_unique_path(output_dir, safe_stem, ".md")
    md_path.write_text(final_markdown, encoding="utf-8")
    print(f"Report written to '{md_path}'")

    # PDF/DOCX 共用同一文件名主体，使三个文件保持归组。
    shared_stem = md_path.stem

    # 未禁用时生成 PDF
    if not args.no_pdf:
        try:
            pdf_path = await write_md_to_pdf(final_markdown, shared_stem)
            if pdf_path:
                print(f"PDF written to '{pdf_path}'")
        except Exception as e:
            print(f"Warning: PDF generation failed: {e}")

    # 未禁用时生成 DOCX
    if not args.no_docx:
        try:
            docx_path = await write_md_to_word(final_markdown, shared_stem)
            if docx_path:
                print(f"DOCX written to '{docx_path}'")
        except Exception as e:
            print(f"Warning: DOCX generation failed: {e}")

if __name__ == "__main__":
    load_dotenv()
    args = cli.parse_args()
    asyncio.run(main(args))
