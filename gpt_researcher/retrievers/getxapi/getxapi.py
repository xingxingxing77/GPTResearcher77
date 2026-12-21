"""GPT Researcher 的 GetXAPI X/Twitter 检索器。"""

import json
import logging
import os
import urllib.parse
import urllib.request

from ...tools.adapters.search import ErrorSignalMixin, RetrieverNotConfigured

logger = logging.getLogger(__name__)


class GetXAPISearch(ErrorSignalMixin):
    """
    GetXAPI X/Twitter 搜索检索器。

    通过 GetXAPI REST API 搜索推文，并以所有 GPT Researcher 检索器
    通用的 {title, href, body} 格式返回结果。

    请在环境变量中设置 GETXAPI_API_KEY。可在 https://getxapi.com 获取。
    """

    def __init__(self, query, query_domains=None, **kwargs):
        self.query = query
        self.query_domains = query_domains
        self.api_key = self.get_api_key()
        self._reset_outcome()

    def get_api_key(self):
        api_key = os.environ.get("GETXAPI_API_KEY")
        if not api_key:
            raise RetrieverNotConfigured("getxapi", "GETXAPI_API_KEY")
        return api_key

    def search(self, max_results=10):
        """
        通过 GetXAPI 高级搜索查询 X/Twitter。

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
        params = urllib.parse.urlencode({"q": self.query})
        url = f"https://api.getxapi.com/twitter/tweet/advanced_search?{params}"

        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": "gpt-researcher/1.0",
        })

        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        tweets = data.get("tweets") or data.get("data") or []
        search_results = []

        for tweet in tweets[:max_results]:
            author = tweet.get("author") or {}
            username = (
                author.get("userName")
                or author.get("username")
                or author.get("screen_name")
                or tweet.get("username")
                or "unknown"
            )
            text = tweet.get("text") or tweet.get("full_text") or ""
            tweet_id = tweet.get("id") or tweet.get("id_str") or ""

            likes = tweet.get("likeCount") or tweet.get("favorite_count") or 0
            retweets = tweet.get("retweetCount") or tweet.get("retweet_count") or 0
            replies = tweet.get("replyCount") or tweet.get("reply_count") or 0
            views = tweet.get("viewCount") or tweet.get("view_count") or 0

            truncated = text[:80] + ("..." if len(text) > 80 else "")

            search_results.append({
                "title": f"@{username}: {truncated}",
                "href": f"https://x.com/{username}/status/{tweet_id}",
                "body": f"{text}\n\n[likes:{likes} retweets:{retweets} replies:{replies} views:{views}]",
            })

        return search_results
