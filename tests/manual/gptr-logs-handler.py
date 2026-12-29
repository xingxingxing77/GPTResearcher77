import logging
from typing import List, Dict, Any
import asyncio
from gpt_researcher import GPTResearcher
from backend.server.server_utils import CustomLogsHandler

async def run() -> None:
    query = "What happened in the latest burning man floods?"
    report_type = "research_report"
    report_source = "online"
    tone = "informative"
    config_path = None

    custom_logs_handler = CustomLogsHandler(None, query)

    researcher = GPTResearcher(
        query=query,
        report_type=report_type,
        report_source=report_source,
        tone=tone,
        config_path=config_path,
        websocket=custom_logs_handler
    )

    await researcher.conduct_research()
    report = await researcher.write_report()
    logging.info("Report generated successfully.")

    return report

if __name__ == "__main__":
    asyncio.run(run())
