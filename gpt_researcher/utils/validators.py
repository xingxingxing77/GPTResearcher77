"""GPT Researcher 的 Pydantic 校验模型。"""

from typing import List

from pydantic import BaseModel, Field


class Subtopic(BaseModel):
    """表示单个研究子主题的模型。

    Attributes:
        task: 子主题任务的名称或描述。
    """
    task: str = Field(description="任务名称", min_length=1)


class Subtopics(BaseModel):
    """表示一组研究子主题的模型。

    用于解析和校验 LLM 在研究规划阶段生成的子主题列表。

    Attributes:
        subtopics: Subtopic 对象列表。
    """
    subtopics: List[Subtopic] = []
