from dotenv import load_dotenv
import logging
from pathlib import Path

# 若 logs 目录不存在则创建
logs_dir = Path("logs")
logs_dir.mkdir(exist_ok=True)

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        # 用于常规应用日志的文件 handler
        logging.FileHandler('logs/app.log'),
        # 用于控制台输出的 stream handler
        logging.StreamHandler()
    ]
)

# 抑制 fontTools 的冗长日志
logging.getLogger('fontTools').setLevel(logging.WARNING)
logging.getLogger('fontTools.subset').setLevel(logging.WARNING)
logging.getLogger('fontTools.ttLib').setLevel(logging.WARNING)

# 创建 logger 实例
logger = logging.getLogger(__name__)

load_dotenv()

from backend.server.app import app

if __name__ == "__main__":
    import uvicorn
    
    logger.info("Starting server...")
    uvicorn.run(app, host="0.0.0.0", port=8000)
