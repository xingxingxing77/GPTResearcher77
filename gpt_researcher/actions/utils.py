from typing import Dict, Any, Callable
from ..utils.logger import get_formatted_logger
from ..events import EventKind, get_event_bus, has_task_bus

logger = get_formatted_logger()


async def stream_output(
    type, content, output, websocket=None, output_log=True, metadata=None
):
    if has_task_bus():
        bus = get_event_bus()
        if type in ("images", "generated_images"):
            bus.emit(
                EventKind.IMAGES,
                content,
                output,
                data=metadata,
                verbose_only=False,
                frontend_type=type,
            )
        elif content == "error":
            bus.emit(EventKind.ERROR, "error", output, data=metadata)
        elif content == "warning":
            bus.emit(EventKind.WARNING, "warning", output, data=metadata)
        else:
            bus.progress(content, output, data=metadata)
        return

    if (not websocket or output_log) and type != "images":
        try:
            logger.info(f"{output}")
        except UnicodeEncodeError:
            logger.error(output.encode(
                'cp1252', errors='replace').decode('cp1252'))

    if websocket:
        await websocket.send_json(
            {"type": type, "content": content,
                "output": output, "metadata": metadata}
        )


async def safe_send_json(websocket: Any, data: Dict[str, Any]) -> None:
    try:
        await websocket.send_json(data)
    except Exception as e:
        error_type = type(e).__name__
        error_msg = str(e)
        logger.error(
            f"通过 WebSocket 发送 JSON 时出错：{error_type}: {error_msg}",
            exc_info=True
        )
        if "closed" in error_msg.lower() or "connection" in error_msg.lower():
            logger.warning("WebSocket 连接似乎已关闭，客户端可能已断开。")
        elif "timeout" in error_msg.lower():
            logger.warning("WebSocket 发送操作超时，客户端可能无响应。")


def calculate_cost(
    prompt_tokens: int,
    completion_tokens: int,
    model: str
) -> float:
    costs = {
        "gpt-3.5-turbo": 0.002,
        "gpt-4": 0.03,
        "gpt-4-32k": 0.06,
        "gpt-4o": 0.00001,
        "gpt-4o-mini": 0.000001,
        "o3-mini": 0.0000005,
    }

    model = model.lower()
    if model not in costs:
        logger.warning(
            f"未知模型：{model}。成本计算可能不准确。")
        return 0.0001

    cost_per_1k = costs[model]
    total_tokens = prompt_tokens + completion_tokens
    return (total_tokens / 1000) * cost_per_1k


def format_token_count(count: int) -> str:
    return f"{count:,}"


async def update_cost(
    prompt_tokens: int,
    completion_tokens: int,
    model: str,
    websocket: Any
) -> None:
    cost = calculate_cost(prompt_tokens, completion_tokens, model)
    total_tokens = prompt_tokens + completion_tokens

    await safe_send_json(websocket, {
        "type": "cost",
        "data": {
            "total_tokens": format_token_count(total_tokens),
            "prompt_tokens": format_token_count(prompt_tokens),
            "completion_tokens": format_token_count(completion_tokens),
            "total_cost": f"${cost:.4f}"
        }
    })


def create_cost_callback(websocket: Any) -> Callable:
    async def cost_callback(
        prompt_tokens: int,
        completion_tokens: int,
        model: str
    ) -> None:
        await update_cost(prompt_tokens, completion_tokens, model, websocket)

    return cost_callback
