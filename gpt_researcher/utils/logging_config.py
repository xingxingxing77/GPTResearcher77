import logging
import json
import os
import time
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

_LOG_WRITE_INTERVAL_S = 0.5

_task_json_handler: ContextVar = ContextVar("task_json_handler", default=None)


def set_task_json_handler(handler):
    return _task_json_handler.set(handler)


def reset_task_json_handler(token) -> None:
    _task_json_handler.reset(token)


def get_task_json_handler():
    handler = _task_json_handler.get()
    if handler is not None:
        return handler
    return get_json_handler()

class JSONResearchHandler:
    def __init__(self, json_file):
        self.json_file = json_file
        self.research_data = {
            "timestamp": datetime.now().isoformat(),
            "events": [],
            "content": {
                "query": "",
                "sources": [],
                "context": [],
                "report": "",
                "costs": 0.0
            }
        }
        self._dirty = False
        self._last_write = 0.0

    def _maybe_save(self):
        if not self._dirty:
            return
        if time.monotonic() - self._last_write >= _LOG_WRITE_INTERVAL_S:
            self._save_json()

    def flush(self):
        if self._dirty:
            self._save_json()

    def log_event(self, event_type: str, data: dict):
        self.research_data["events"].append({
            "timestamp": datetime.now().isoformat(),
            "type": event_type,
            "data": data
        })
        self._dirty = True
        self._maybe_save()

    def record(self, payload: dict):
        if payload.get("type") == "logs":
            self.research_data["events"].append({
                "timestamp": datetime.now().isoformat(),
                "type": "event",
                "data": payload
            })
        else:
            self.research_data["content"].update(payload)
        self._dirty = True
        self._maybe_save()

    def update_content(self, key: str, value):
        self.research_data["content"][key] = value
        self._dirty = True
        self._save_json()

    def _save_json(self):
        with open(self.json_file, 'w') as f:
            json.dump(self.research_data, f, indent=2)
        self._dirty = False
        self._last_write = time.monotonic()

def setup_research_logging():
    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    log_file = logs_dir / f"research_{timestamp}.log"
    json_file = logs_dir / f"research_{timestamp}.json"
    
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    
    research_logger = logging.getLogger('research')
    research_logger.setLevel(logging.INFO)
    
    research_logger.handlers.clear()
    
    research_logger.addHandler(file_handler)
    
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    research_logger.addHandler(console_handler)
    
    research_logger.propagate = False
    
    json_handler = JSONResearchHandler(json_file)
    research_logger.json_handler = json_handler

    from ..events import LoggingSink, TaskJsonLogSink, TimelineSink, new_event_bus, set_process_bus
    bus = new_event_bus(task_id="process")
    bus.attach(TaskJsonLogSink(json_handler, progress_as_event=False))
    bus.attach(LoggingSink(research_logger))
    timeline = TimelineSink(task_id="process")
    bus.attach(timeline)
    set_process_bus(bus)
    research_logger.timeline_sink = timeline

    return str(log_file), str(json_file), research_logger, json_handler


def flush_process_bus() -> None:
    from ..events import get_event_bus

    research_logger = logging.getLogger("research")
    timeline = getattr(research_logger, "timeline_sink", None)
    if timeline is not None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            timeline.write(str(Path("logs") / f"research_{timestamp}_timeline.json"))
        except Exception:
            pass
    get_event_bus().flush()

def get_research_logger():
    return logging.getLogger('research')

def get_json_handler():
    return getattr(logging.getLogger('research'), 'json_handler', None)
