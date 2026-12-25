import asyncio
from dotenv import load_dotenv
from gpt_researcher.config.config import Config
from gpt_researcher.actions.retriever import get_retrievers
from gpt_researcher.stages.research_conductor import ResearchConductor
import pprint
# 从 .env 文件加载环境变量
load_dotenv()

async def test_scrape_data_by_query():
    # 初始化 Config 对象
    config = Config()

    # 根据当前配置获取检索器
    retrievers = get_retrievers({}, config)
    print("Retrievers:", retrievers)

    # 创建带必要属性的 mock researcher 对象
    class MockResearcher:
        def init(self):
            self.retrievers = retrievers
            self.cfg = config
            self.verbose = True
            self.websocket = None
            self.scraper_manager = None  # Mock or implement scraper manager
            self.vector_store = None  # Mock or implement vector store

    researcher = MockResearcher()
    research_conductor = ResearchConductor(researcher)
    # print('research_conductor',dir(research_conductor))
    # print('MockResearcher',dir(researcher))
    # 定义用于测试的子查询
    sub_query = "design patterns for autonomous ai agents"

    # 遍历所有检索器
    for retriever_class in retrievers:
        # 用子查询实例化检索器
        retriever = retriever_class(sub_query)

        # 使用当前检索器执行搜索
        search_results = await asyncio.to_thread(
            retriever.search, max_results=10
        )

        print("\033[35mSearch results:\033[0m")
        pprint.pprint(search_results, indent=4, width=80)

if __name__ == "__main__":
    asyncio.run(test_scrape_data_by_query())