import asyncio
from dotenv import load_dotenv
from gpt_researcher.config.config import Config
from gpt_researcher.actions.retriever import get_retrievers
from gpt_researcher.stages.research_conductor import ResearchConductor
import pprint
load_dotenv()

async def test_scrape_data_by_query():
    config = Config()

    retrievers = get_retrievers({}, config)
    print("Retrievers:", retrievers)

    class MockResearcher:
        def init(self):
            self.retrievers = retrievers
            self.cfg = config
            self.verbose = True
            self.websocket = None
            self.scraper_manager = None
            self.vector_store = None

    researcher = MockResearcher()
    research_conductor = ResearchConductor(researcher)
    sub_query = "design patterns for autonomous ai agents"

    for retriever_class in retrievers:
        retriever = retriever_class(sub_query)

        search_results = await asyncio.to_thread(
            retriever.search, max_results=10
        )

        print("\033[35mSearch results:\033[0m")
        pprint.pprint(search_results, indent=4, width=80)

if __name__ == "__main__":
    asyncio.run(test_scrape_data_by_query())