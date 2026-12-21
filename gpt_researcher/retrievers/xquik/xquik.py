# Xquik X/Twitter 检索器
#
# 在 X（Twitter）上搜索实时观点、开发讨论、
# 产品反馈、突发新闻和专家意见。
# 每条推文 $0.00015 —— 比官方 X API 便宜 33 倍。

import json
import logging
import os
import urllib.parse
import urllib.request

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class XquikSearch(ErrorSignalMixin):
    """
    Xquik X/Twitter 搜索检索器。

    通过 Xquik REST API 搜索推文，并以所有 GPT Researcher 检索器
    通用的 {title, href, body} 格式返回结果。

    请在环境变量中设置 XQUIK_API_KEY。可在 https://xquik.com 获取。
    """

    def __init__(self, query, query_domains=None, **kwargs):
        self.query = query
        self.query_domains = query_domains
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("XQUIK_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("xquik", "XQUIK_API_KEY")
        return api_key

    def search(self, max_results=10):
        """
        通过 Xquik API 搜索 X/Twitter。

        Returns:
            list: 搜索结果，格式为 [{title, href, body}, ...]
        """
        self._reset_outcome()
        print(f"正在用查询搜索 X/Twitter：{self.query}……")

        try:
            results = self._search_tweets(max_results)
            return results or self._empty()
        except Exception as e:
            logger.warning(f"错误：{e}。获取 X/Twitter 来源失败，将返回空结果。")
            return self._fail(e)

    def _search_tweets(self, max_results):
        params = urllib.parse.urlencode({
            "q": self.query,
            "limit": min(max_results, 200),
            "queryType": "Top",
        })
        url = f"https://xquik.com/api/v1/x/tweets/search?{params}"

        req = urllib.request.Request(url, headers={
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "User-Agent": "gpt-researcher/1.0",
        })

        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        # 使用 `or` 兼容声明为 JSON null 的字段（"tweets": null、
        # "author": null、"text": null），避免 None 绕过 `.get()` 的默认值，
        # 在下方切片/属性访问时崩溃——这种异常会被 search() 的宽泛 except
        # 吞掉，导致所有结果被静默丢弃。与同类的 GetXAPI 检索器保持一致。
        tweets = data.get("tweets") or []
        search_results = []

        for tweet in tweets[:max_results]:
            author = tweet.get("author") or {}
            username = author.get("username") or "unknown"
            text = tweet.get("text") or ""
            tweet_id = tweet.get("id") or ""

            likes = tweet.get("likeCount", 0)
            retweets = tweet.get("retweetCount", 0)
            views = tweet.get("viewCount", 0)

            engagement = f"{likes} likes, {retweets} RTs"
            if views:
                engagement += f", {views} views"

            search_results.append({
                "title": f"@{username}: {text[:120]}{'...' if len(text) > 120 else ''}",
                "href": f"https://x.com/{username}/status/{tweet_id}",
                "body": f"{text}\n\n[{engagement}]",
            })

        return search_results
