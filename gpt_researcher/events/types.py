"""计划 106：事件类型定义。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    STEP_START = "step.start"
    STEP_END = "step.end"
    PROGRESS = "ui.progress"        # 原 stream_output 的 logs 消息
    WARNING = "ui.warning"          # content 为 warning 的 logs 消息
    ERROR = "ui.error"              # content 为 error 的 logs 消息
    IMAGES = "ui.images"            # 原 stream_output 的 images 消息
    TOOL_CALL = "tool.call"
    TOOL_RESULT = "tool.result"
    MODEL_CALL = "model.call"
    MODEL_RESULT = "model.result"
    GAP = "gap.detected"
    GAP_ACTION = "gap.action"
    LEGACY = "legacy"               # 原 log_event 透传的事件，事件名放 legacy_type


@dataclass
class Event:
    kind: EventKind
    step: str
    message: str = ""
    data: Any = field(default_factory=dict)
    legacy_type: str = ""
    frontend_type: str = ""         # IMAGES 消息的前端 type（旧调用有 images / generated_images 两种）
    verbose_only: bool = True
    to_frontend: bool = True
    mono: float = field(default_factory=time.monotonic)
    ts: str = field(default_factory=lambda: datetime.now().isoformat())
