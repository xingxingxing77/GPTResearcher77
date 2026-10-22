# SerpApi 检索器

# 依赖库
import os
import requests
import urllib.parse


class SerpApiSearch():
    """
    SerpApi 检索器
    """
    def __init__(self, query, query_domains=None):
        """
        初始化 SerpApiSearch 对象
        Args:
            query:
        """
        self.query = query
        self.query_domains = query_domains or None
        self.api_key = self.get_api_key()

    def get_api_key(self):
        """
        获取 SerpApi 的 API key
        Returns:

        """
        try:
            api_key = os.environ["SERPAPI_API_KEY"]
        except Exception:
            raise Exception("未找到 SerpApi API key。请设置 SERPAPI_API_KEY 环境变量。"
                            "可在 https://serpapi.com/ 获取密钥")
        return api_key

    def search(self, max_results=7):
        """
        搜索查询
        Returns:

        """
        print("SerpApiSearch: 正在用查询 {0} 搜索……".format(self.query))
        """适用于使用 SerpApi 的通用互联网搜索查询。"""

        url = "https://serpapi.com/search.json"

        search_query = self.query
        if self.query_domains:
            # 在搜索查询中追加 site:domain1 OR site:domain2 OR ...
            search_query += " site:" + " OR site:".join(self.query_domains)

        params = {
            "q": search_query,
            "api_key": self.api_key
        }
        encoded_url = url + "?" + urllib.parse.urlencode(params)
        search_response = []
        try:
            response = requests.get(encoded_url, timeout=10)
            if response.status_code == 200:
                search_results = response.json()
                if search_results:
                    # 若响应中没有 organic 结果（例如错误载荷，
                    # 或查询无匹配），会没有 "organic_results" 键；
                    # 此时默认取 []，而不是抛 KeyError。
                    results = search_results.get("organic_results") or []
                    results_processed = 0
                    for result in results:
                        if results_processed >= max_results:
                            break
                        link = result.get("link")
                        # 没有链接的结果无法使用，直接跳过，
                        # 而不是输出 href=None 的条目。
                        if not link:
                            continue
                        # 跳过 youtube 结果
                        if "youtube.com" in link:
                            continue
                        search_result = {
                            "title": result.get("title", ""),
                            "href": link,
                            "body": result.get("snippet", ""),
                        }
                        search_response.append(search_result)
                        results_processed += 1
        except Exception as e:
            print(f"错误：{e}。获取来源失败，将返回空结果。")
            search_response = []

        return search_response
