from colorama import Fore, Style
from enum import Enum

from gpt_researcher.events import EventKind, get_event_bus


class AgentColor(Enum):
    RESEARCHER = Fore.LIGHTBLUE_EX
    EDITOR = Fore.YELLOW
    WRITER = Fore.LIGHTGREEN_EX
    PUBLISHER = Fore.MAGENTA
    REVIEWER = Fore.CYAN
    REVISOR = Fore.LIGHTWHITE_EX
    MASTER = Fore.LIGHTYELLOW_EX
    FACT_CHECKER = Fore.LIGHTCYAN_EX
    VISUALIZER = Fore.LIGHTMAGENTA_EX


def print_agent_output(output: str, agent: str = "RESEARCHER"):
    print(f"{AgentColor[agent].value}{agent}: {output}{Style.RESET_ALL}")


def emit_progress(step: str, message: str, agent: str, *, to_frontend: bool = True) -> None:
    """多智能体播报统一出口：进事件总线（时间线/日志/前端订阅者）。"""
    bus = get_event_bus()
    data = {"agent": agent}
    if to_frontend:
        bus.emit(
            EventKind.PROGRESS,
            step,
            message,
            data=data,
            to_frontend=True,
            verbose_only=False,
        )
    else:
        bus.emit(
            EventKind.PROGRESS,
            step,
            message,
            data=data,
            to_frontend=False,
            verbose_only=False,
        )
