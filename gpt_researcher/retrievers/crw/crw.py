"""GPT Researcher 的 fastCRW API 搜索检索器。

本模块提供 CRWRetriever 类，用于通过 fastCRW 执行网络搜索。
fastCRW 是兼容 Firecrawl 的网页数据引擎（单二进制，可自托管或使用托管云）。
"""

import json
import os

import requests


class CRWRetriever:
    """
    fastCRW API 检索器
    """

    def __init__(self, query, headers=None, topic="general", query_domains=None):
        """
        初始化 CRWRetriever 对象。

        Args:
            query (str): 搜索查询字符串。
            headers (dict, optional): 请求中附带的额外请求头，默认为 None。
            topic (str, optional): 搜索主题，默认为 "general"。
            query_domains (list, optional): 搜索限定的域名列表，默认为 None。
        """
        input_headers = headers or {}
        self.query = query
        self.topic = topic
        self.base_url = self.get_base_url(input_headers)
        self.api_key = self.get_api_key(input_headers)
        self.headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            self.headers["Authorization"] = f"Bearer {self.api_key}"
        self.query_domains = query_domains or None

    def get_api_key(self, headers):
        """
        获取 fastCRW 的 API key
        Args:
            headers (dict): 传给检索器的请求头。
        Returns:

        """
        api_key = headers.get("crw_api_key")
        if not api_key:
            try:
                api_key = os.environ["CRW_API_KEY"]
            except KeyError:
                print(
                    "未找到 CRW API key，已置空。若需要检索器，请设置 CRW_API_KEY 环境变量。"
                )
                return ""
        return api_key

    def get_base_url(self, headers):
        """
        获取 fastCRW 的基础 URL，支持自托管覆盖。

        默认为托管云 https://fastcrw.com/api。可通过环境变量 CRW_API_URL
        （或请求头 crw_api_url）指向自托管服务器。
        Args:
            headers (dict): 传给检索器的请求头。
        Returns:
            基础 URL（不含末尾斜杠）。
        """
        base_url = headers.get("crw_api_url") or os.environ.get(
            "CRW_API_URL", "https://fastcrw.com/api"
        )
        return base_url.rstrip("/")

    def _search(self, query: str, max_results: int = 10) -> dict:
        """
        内部搜索方法，负责向 API 发送请求。
        """

        data = {
            "query": query,
            "limit": max_results,
        }

        response = requests.post(
            f"{self.base_url}/v1/search",
            data=json.dumps(data),
            headers=self.headers,
            timeout=100,
        )
        # 若 HTTP 请求返回非成功状态码，这里会抛出 HTTPError
        response.raise_for_status()
        results = response.json()
        # fastCRW 将响应包裹在 {success, error, data} 信封中。
        if results.get("success") is False:
            raise Exception(results.get("error", "fastCRW API 搜索失败。"))
        return results

    def search(self, max_results=10):
        """
        搜索查询
        Returns:

        """
        try:
            # 搜索查询
            results = self._search(self.query, max_results=max_results)
            sources = results.get("data") or []
            if not sources:
                raise Exception("fastCRW API 搜索未找到任何结果。")
            # 返回结果。缺少 "url" 的来源无法使用，直接跳过，
            # 而不是抛出 KeyError 丢弃整批结果。
            search_response = [
                {
                    "href": obj["url"],
                    "body": obj.get("markdown") or obj.get("description", ""),
                }
                for obj in sources
                if obj.get("url")
            ]
        except Exception as e:
            print(f"错误：{e}。获取来源失败，将返回空结果。")
            search_response = []
        return search_response
