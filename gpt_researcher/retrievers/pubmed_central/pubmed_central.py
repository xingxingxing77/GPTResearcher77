import logging
from typing import List, Dict, Any, Optional
import os
import xml.etree.ElementTree as ET
import requests

from ...tools.adapters.search import ErrorSignalMixin

logger = logging.getLogger(__name__)


class PubMedCentralSearch(ErrorSignalMixin):
    """
    PubMed Central 全文搜索
    """

    def __init__(self, query: str, query_domains=None):
        self.base_search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
        self.base_fetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
        
        # 从环境变量获取 API key
        self.api_key = os.getenv('NCBI_API_KEY')
        if not self.api_key:
            print("警告：未设置 NCBI_API_KEY，请求将受到限流。")
        
        self.query = query
        self.db_type = os.getenv('PUBMED_DB', 'pmc')  # 默认使用 PMC 以获取全文
        
        # 环境变量中的可选参数
        self.params = self._populate_params()
        self._reset_outcome()

    def _populate_params(self) -> Dict[str, Any]:
        """
        从以 'PUBMED_ARG_' 为前缀的环境变量中填充参数
        """
        params = {
            key[len('PUBMED_ARG_'):].lower(): value
            for key, value in os.environ.items()
            if key.startswith('PUBMED_ARG_')
        }
        
        # 未提供时设置默认值
        params.setdefault('sort', 'relevance')
        params.setdefault('retmode', 'json')
        return params

    def _search_articles(self, max_results: int) -> Optional[List[str]]:
        """
        根据查询搜索文章 ID
        """
        # 构建带全文过滤条件的搜索查询
        if self.db_type == 'pubmed':
            search_term = f"{self.query} AND (ffrft[filter] OR pmc[filter])"
        else:  # PMC 的文章总是有全文
            search_term = self.query
        
        search_params = {
            "db": self.db_type,
            "term": search_term,
            "retmax": max_results,
            "api_key": self.api_key,
            **self.params  # 包含自定义参数
        }
        
        try:
            response = requests.get(self.base_search_url, params=search_params)
            response.raise_for_status()
            data = response.json()
            
            id_list = data.get('esearchresult', {}).get('idlist', [])
            print(f"找到 {len(id_list)} 篇可获取全文的文章")
            return id_list
            
        except (requests.RequestException, ValueError) as e:
            logger.warning(f"搜索文章失败：{e}")
            self._fail(e)
            return None

    def _fetch_full_text(self, article_id: str) -> Optional[Dict[str, str]]:
        """
        获取单篇文章的全文内容
        """
        fetch_params = {
            "db": "pmc" if self.db_type == "pmc" else "pmc",  # 为获取全文始终从 PMC 拉取
            "id": article_id,
            "rettype": "full",
            "retmode": "xml",
            "api_key": self.api_key
        }
        
        try:
            response = requests.get(self.base_fetch_url, params=fetch_params)
            response.raise_for_status()
            
            # 解析 XML 内容
            try:
                root = ET.fromstring(response.text)
                
                # 提取标题
                title = root.find('.//article-title')
                title_text = title.text if title is not None else ""
                
                # 提取摘要
                abstract = root.find('.//abstract')
                abstract_text = " ".join(abstract.itertext()) if abstract is not None else ""
                
                # 提取正文
                body = root.find('.//body')
                body_text = " ".join(body.itertext()) if body is not None else ""
                
                # 合并全部文本内容
                full_content = f"Title: {title_text}\n\nAbstract: {abstract_text}\n\nBody: {body_text}"
                
                # 构建 URL
                if self.db_type == "pmc" or article_id.startswith("PMC"):
                    url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{article_id}/"
                else:
                    url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/PMC{article_id}/"
                
                return {
                    "href": url,
                    "url": url,
                    "body": full_content,
                    "raw_content": full_content,
                    "title": title_text
                }
                
            except ET.ParseError as e:
                return None
                
        except requests.RequestException as e:
            return None

    def search(self, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        执行搜索并获取全文内容。

        :param max_results: 返回结果的最大数量
        :return: 如下格式的 JSON 响应：
            [
              {
                "url": "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1234567/",
                "raw_content": "文章全文内容……"
              },
              ...
            ]
        """
        self._reset_outcome()
        # 步骤 1：搜索文章 ID。始终返回列表（绝不为 None）：
        # 调用方如 actions.query_processing.get_search_results 声明为
        # -> List[Dict]，stages.research_conductor 也会执行 len(search_results)，
        # 对 None 会抛 TypeError。
        article_ids = self._search_articles(max_results)
        if article_ids is None:
            return []
        if not article_ids:
            return self._empty()
        
        # 步骤 2：逐篇获取全文
        results = []
        for article_id in article_ids:
            article_content = self._fetch_full_text(article_id)
            if article_content:
                results.append(article_content)
        
        return results or self._empty()
