import json
from typing import Dict, Any
from pydantic import BaseModel

class UserSchema(BaseModel):
    id: int
    name: str
    email: str
    age: int
    is_active: bool

def generate_structured_json(schema: BaseModel, data: Dict[str, Any]) -> str:
    """
    基于给定 schema 生成结构化的 JSON 输出
    
    Args:
        schema: 定义 schema 结构的 Pydantic 模型
        data: 包含待结构化数据的字典
    
    Returns:
        str: 包含结构化数据的 JSON 字符串
    """
    try:
        # 用提供的数据创建 schema 实例
        structured_data = schema(**data)
        # 转为 JSON 字符串
        return json.dumps(structured_data.dict(), indent=2)
    except Exception as e:
        return f"Error generating JSON: {str(e)}"

# 示例用法
if __name__ == "__main__":
    sample_data = {
        "id": 1,
        "name": "John Doe",
        "email": "john@example.com",
        "age": 30,
        "is_active": True
    }
    
    json_output = generate_structured_json(UserSchema, sample_data)
    print("Structured JSON Output:")
    print(json_output)
