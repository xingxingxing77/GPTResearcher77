import os
from pathlib import Path
import sys

# 将项目根目录加入 Python 路径
project_root = Path(__file__).parent.parent.parent
sys.path.append(str(project_root))

from backend.server.server_utils import CustomLogsHandler

def test_logs_creation():
    # 打印当前工作目录
    print(f"Current working directory: {os.getcwd()}")
    
    # 打印项目根目录
    print(f"Project root: {project_root}")
    
    # 尝试直接创建 logs 目录
    logs_dir = project_root / "logs"
    print(f"Attempting to create logs directory at: {logs_dir}")
    
    try:
        # 以完整权限创建目录
        os.makedirs(logs_dir, mode=0o777, exist_ok=True)
        print(f"✓ Created directory: {logs_dir}")
        
        # 测试文件创建
        test_file = logs_dir / "test.txt"
        with open(test_file, 'w') as f:
            f.write("Test log entry")
        print(f"✓ Created test file: {test_file}")
        
        # 初始化处理器
        handler = CustomLogsHandler()
        print("✓ CustomLogsHandler initialized")
        
        # 测试 JSON 日志记录
        handler.logs.append({"test": "message"})
        print("✓ Added test log entry")
        
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        print(f"Error type: {type(e)}")
        import traceback
        print(f"Traceback: {traceback.format_exc()}")

if __name__ == "__main__":
    test_logs_creation() 