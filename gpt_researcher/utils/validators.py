
from typing import List

from pydantic import BaseModel, Field


class Subtopic(BaseModel):
    task: str = Field(description="任务名称", min_length=1)


class Subtopics(BaseModel):
    subtopics: List[Subtopic] = []
