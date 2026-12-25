import pytest
import asyncio
from pathlib import Path
import sys
import logging

# 将项目根目录加入 Python 路径
project_root = Path(__file__).parent.parent.parent
sys.path.append(str(project_root))

# 配置基础日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@pytest.mark.live
@pytest.mark.asyncio
async def test_researcher_logging():  # Renamed function to be more specific
    """
    验证研究者日志基础设施的测试套件。
    确保日志文件被正确创建并格式化。
    """
    try:
        # 在此导入，便于捕获导入错误
        from backend.server.server_utils import Researcher
        logger.info("Successfully imported Researcher class")
        
        # 创建以日志为关注点的研究者实例
        researcher = Researcher(
            query="Test query for logging verification",
            report_type="research_report"
        )
        logger.info("Created Researcher instance")
        
        # 执行研究
        report = await researcher.research()
        logger.info("Research completed successfully!")
        logger.info(f"Report length: {len(report)}")
        
        # 报告基础断言
        assert report is not None
        assert len(report) > 0
        
        # 日志文件的详细验证
        logs_dir = Path(project_root) / "logs"
        log_files = list(logs_dir.glob("research_*.log"))
        json_files = list(logs_dir.glob("research_*.json"))
        
        # 验证日志文件存在
        assert len(log_files) > 0, "No log files were created"
        assert len(json_files) > 0, "No JSON files were created"
        
        # 记录发现
        logger.info(f"\nFound {len(log_files)} log files:")
        for log_file in log_files:
            logger.info(f"- {log_file.name}")
            # 可在此增加对日志文件格式/内容的额外检查
            
        logger.info(f"\nFound {len(json_files)} JSON files:")
        for json_file in json_files:
            logger.info(f"- {json_file.name}")
            # 可在此增加对 JSON 文件结构的额外检查
            
    except ImportError as e:
        logger.error(f"Import error: {e}")
        logger.error("Make sure gpt_researcher is installed and in your PYTHONPATH")
        raise
    except Exception as e:
        logger.error(f"Error during research: {e}")
        raise

if __name__ == "__main__":
    pytest.main([__file__]) 