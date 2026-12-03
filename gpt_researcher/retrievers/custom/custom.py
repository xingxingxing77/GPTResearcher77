from typing import Any, Dict, List
import requests
import os


class CustomRetriever:
    """
    自定义 API 检索器
    """

    # 工作记忆层用：本检索器能把失败信号透出到 last_error
    error_signal = True

    def __init__(self, query: str, query_domains=None):
        self.endpoint = os.getenv('RETRIEVER_ENDPOINT')
        if not self.endpoint:
            raise ValueError("未设置 RETRIEVER_ENDPOINT 环境变量")

        self.params = self._populate_params()
        self.query = query
        self.last_error: Dict[str, Any] | None = None

    def _populate_params(self) -> Dict[str, Any]:
        """
        从以 'RETRIEVER_ARG_' 为前缀的环境变量中填充参数
        """
        return {
            key[len('RETRIEVER_ARG_'):].lower(): value
            for key, value in os.environ.items()
            if key.startswith('RETRIEVER_ARG_')
        }

    def search(self, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        使用自定义检索器端点执行搜索。

        :param max_results: 返回结果的最大数量（目前未使用）
        :return: 如下格式的 JSON 响应：
            [
              {
                "url": "http://example.com/page1",
                "raw_content": "第 1 页内容"
              },
              {
                "url": "http://example.com/page2",
                "raw_content": "第 2 页内容"
              }
            ]
        """
        try:
            response = requests.get(
                self.endpoint,
                params={**self.params, "query": self.query},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as e:
            # ValueError 涵盖 JSONDecodeError（其子类）及其他解析失败。
            # 只记录错误信号，不抛出、不重试：答案行为保持不变，
            # 由工作记忆层区分"检索真故障"与"资料本来就没有"。
            self.last_error = {
                "type": type(e).__name__,
                "message": str(e)[:200],
                "status": getattr(
                    getattr(e, "response", None), "status_code", None
                ),
            }
            print(f"获取搜索结果失败：{e}")
            return []

        self.last_error = None

        # 约定：调用方会迭代返回值。JSON 主体为 null 或载荷不是列表时，
        # 以前会在后续流程中表现为 TypeError（或曾文档化的 Optional）。
        # 这里始终返回列表。
        if payload is None:
            return []
        if not isinstance(payload, list):
            print(
                "自定义检索器的响应必须是包含 "
                "{url, raw_content} 对象的 JSON 列表；实际得到 "
                f"{type(payload).__name__}"
            )
            return []
        return payload
