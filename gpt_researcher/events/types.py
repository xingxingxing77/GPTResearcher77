
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    STEP_START = "step.start"
    STEP_END = "step.end"
    PROGRESS = "ui.progress"
    WARNING = "ui.warning"
    ERROR = "ui.error"
    IMAGES = "ui.images"
    TOOL_CALL = "tool.call"
    TOOL_RESULT = "tool.result"
    MODEL_CALL = "model.call"
    MODEL_RESULT = "model.result"
    GAP = "gap.detected"
    GAP_ACTION = "gap.action"
    LEGACY = "legacy"


@dataclass
class Event:
    kind: EventKind
    step: str
    message: str = ""
    data: Any = field(default_factory=dict)
    legacy_type: str = ""
    frontend_type: str = ""
    verbose_only: bool = True
    to_frontend: bool = True
    mono: float = field(default_factory=time.monotonic)
    ts: str = field(default_factory=lambda: datetime.now().isoformat())
