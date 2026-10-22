# Bing 搜索检索器

# 依赖库
import os
import requests
import json
import logging


class BingSearch():
    """
    Bing 搜索检索器
    """

    def __init__(self, query, query_domains=None):
        """
        初始化 BingSearch 对象
        Args:
            query:
        """
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()
        self.logger = logging.getLogger(__name__)

    def get_api_key(self):
        """
        获取 Bing 的 API key
        Returns:

        """
        try:
            api_key = os.environ["BING_API_KEY"]
        except Exception:
            raise Exception(
                "未找到 Bing API key。请设置 BING_API_KEY 环境变量。")
        return api_key

    def search(self, max_results=7) -> list[dict[str]]:
        """
        搜索查询
        Returns:

        """
        print("正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 Bing API 的通用互联网搜索查询。"""

        # 搜索查询
        url = "https://api.bing.microsoft.com/v7.0/search"

        headers = {
            'Ocp-Apim-Subscription-Key': self.api_key,
            'Content-Type': 'application/json'
        }
        # TODO: 增加对查询域名的支持
        params = {
            "responseFilter": "Webpages",
            "q": self.query,
            "count": max_results,
            "setLang": "en-GB",
            "textDecorations": False,
            "textFormat": "HTML",
            "safeSearch": "Strict"
        }

        resp = requests.get(url, headers=headers, params=params)

        # 预处理结果
        if resp is None:
            return []
        try:
            search_results = json.loads(resp.text)
            results = search_results.get("webPages", {}).get("value", [])
        except Exception as e:
            self.logger.error(
                f"解析 Bing 搜索结果时出错：{e}。将返回空结果。")
            return []
        if not results:
            self.logger.warning(f"查询 {self.query} 未找到任何搜索结果")
            return []

        # 将结果归一化为与其他搜索 API 一致的格式
        search_response = []
        for result in results:
            url = result.get("url", "")
            # 跳过 youtube 结果
            if "youtube.com" in url:
                continue
            search_response.append({
                "title": result.get("name", ""),
                "href": url,
                "body": result.get("snippet", ""),
            })

        return search_response
