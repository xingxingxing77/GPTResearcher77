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


cli = argparse.ArgumentParser(
    description="Generate a research report.",
    formatter_class=RawTextHelpFormatter)


cli.add_argument(
    "query",
    type=str,
    help="The query to conduct research on.")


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
    choices=choices,
    required=True)


cli.add_argument(
    "--tone",
    type=str,
    help="The tone of the report (optional).",
    choices=["objective", "formal", "analytical", "persuasive", "informative",
            "explanatory", "descriptive", "critical", "comparative", "speculative",
            "reflective", "narrative", "humorous", "optimistic", "pessimistic"],
    default="objective"
)


cli.add_argument(
    "--encoding",
    type=str,
    help="The encoding to use for the output file (default: utf-8).",
    default="utf-8"
)


cli.add_argument(
    "--query_domains",
    type=str,
    help="A comma-separated list of domains to search for the query.",
    default=""
)


cli.add_argument(
    "--report_source",
    type=str,
    help="The source of information for the report.",
    choices=["web", "local", "hybrid", "azure", "langchain_documents",
             "langchain_vectorstore", "static"],
    default="web"
)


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


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_filename(name: str, max_len: int = 60) -> str:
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
    def _yaml_quote(v: str) -> str:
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
    candidate = output_dir / f"{stem}{ext}"
    if not candidate.exists():
        return candidate
    i = 2
    while True:
        candidate = output_dir / f"{stem}_{i}{ext}"
        if not candidate.exists():
            return candidate
        i += 1



async def main(args):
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
        researcher = getattr(detailed_report, "gpt_researcher", None)
    else:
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

    shared_stem = md_path.stem

    if not args.no_pdf:
        try:
            pdf_path = await write_md_to_pdf(final_markdown, shared_stem)
            if pdf_path:
                print(f"PDF written to '{pdf_path}'")
        except Exception as e:
            print(f"Warning: PDF generation failed: {e}")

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
