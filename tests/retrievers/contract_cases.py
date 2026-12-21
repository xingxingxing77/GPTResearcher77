"""计划 110 任务 1：21 个检索器的契约测试替身与场景登记。

每个检索器登记三件事：
- 怎么造假响应（按场景返回 ok/empty/http_500/timeout/http_429）；
- 怎么造假环境（给必填配置填测试值，或缺指定的那一个）；
- 怎么造检索器实例（MCP 用自己的假实例）。

只替换外部传输，不碰检索器内部逻辑。缺可选依赖的检索器记“未测”，
由 unavailable_reason() 给出明确原因。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import urllib.error
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import requests


_ENV_DEFAULTS = {
    "BING_API_KEY": "test-key",
    "BOCHA_API_KEY": "test-key",
    "BRAVE_API_KEY": "test-key",
    "CRW_API_KEY": "test-key",
    "EXA_API_KEY": "test-key",
    "GETXAPI_API_KEY": "test-key",
    "GOOGLE_API_KEY": "test-key",
    "GOOGLE_CX_KEY": "test-cx",
    "GROUNDROUTE_API_KEY": "test-key",
    "SEARCHAPI_API_KEY": "test-key",
    "SEARX_URL": "https://searx.test/",
    "SERPAPI_API_KEY": "test-key",
    "SERPER_API_KEY": "test-key",
    "TAVILY_API_KEY": "test-key",
    "XQUIK_API_KEY": "test-key",
    "RETRIEVER_ENDPOINT": "https://custom.test/search",
}


@contextmanager
def fake_env(missing: str | None = None):
    """填好测试环境变量；missing 指定的变量会被清空。"""
    keys = set(_ENV_DEFAULTS)
    if missing:
        keys.add(missing)
    saved = {key: os.environ.get(key) for key in keys}
    for key in keys:
        if key == missing:
            os.environ.pop(key, None)
        else:
            os.environ[key] = _ENV_DEFAULTS.get(key, "test-key")
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str | None = None):
        self.status_code = status_code
        self._payload = payload
        if text is None:
            try:
                text = json.dumps(payload)
            except (TypeError, ValueError):
                text = str(payload)
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error


class _UrllibResponse:
    status = 200

    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(status: int) -> requests.HTTPError:
    error = requests.HTTPError(f"HTTP {status}")
    error.response = FakeResponse(status, {"error": "boom"})
    return error


def _requests_transport(module_path: str, method: str, ok_payload, empty_payload, text: bool = False):
    @contextmanager
    def transport(scenario: str):
        mod = importlib.import_module(module_path)
        if scenario == "timeout":
            def fake(*args, **kwargs):
                raise requests.Timeout("timed out")
        else:
            if scenario == "ok":
                status, payload = 200, ok_payload
            elif scenario == "empty":
                status, payload = 200, empty_payload
            else:
                status, payload = int(scenario.split("_")[1]), {"error": "boom"}
            response = FakeResponse(status, payload, text=None if not text else json.dumps(payload))

            def fake(*args, **kwargs):
                return response

        with patch.object(mod.requests, method, side_effect=fake):
            yield
    return transport


def _urllib_transport(module_path: str, ok_payload, empty_payload):
    @contextmanager
    def transport(scenario: str):
        mod = importlib.import_module(module_path)
        if scenario == "timeout":
            def fake(*args, **kwargs):
                raise TimeoutError("timed out")
        elif scenario in ("http_500", "http_429"):
            status = int(scenario.split("_")[1])

            def fake(*args, **kwargs):
                raise urllib.error.HTTPError("https://example.test", status, "err", {}, None)
        else:
            payload = ok_payload if scenario == "ok" else empty_payload
            data = json.dumps(payload).encode("utf-8")

            def fake(*args, **kwargs):
                return _UrllibResponse(data)

        with patch.object(mod.urllib.request, "urlopen", side_effect=fake):
            yield
    return transport


class Case:
    def __init__(self, transport, build=None, unavailable=None):
        self.fake_transport = transport
        self.fake_env = fake_env
        self.build = build or (lambda cls: cls("q"))
        self._unavailable = unavailable

    def unavailable_reason(self) -> str | None:
        return self._unavailable


# ---------------------------------------------------------------- requests 类


def _requests_case(module_path, method, ok_payload, empty_payload, text=False):
    return Case(_requests_transport(module_path, method, ok_payload, empty_payload, text=text))


# ---------------------------------------------------------------- 第三方库类


@contextmanager
def _duckduckgo_transport(scenario: str):
    class FakeDDGS:
        def __init__(self, *args, **kwargs):
            pass

        def text(self, query, region="wt-wt", max_results=5):
            if scenario == "timeout":
                raise requests.Timeout("timed out")
            if scenario in ("http_500", "http_429"):
                raise _http_error(int(scenario.split("_")[1]))
            if scenario == "empty":
                return []
            return [{"title": "t", "href": "https://example.test/1", "body": "s"}]

    with patch("ddgs.DDGS", FakeDDGS):
        yield


@contextmanager
def _arxiv_transport(scenario: str):
    mod = importlib.import_module("gpt_researcher.retrievers.arxiv.arxiv")

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def results(self, search):
            if scenario == "timeout":
                raise requests.Timeout("timed out")
            if scenario in ("http_500", "http_429"):
                raise _http_error(int(scenario.split("_")[1]))
            if scenario == "empty":
                return iter(())
            return iter([
                SimpleNamespace(
                    title="Paper",
                    pdf_url="https://arxiv.org/pdf/1",
                    summary="Abstract",
                )
            ])

    with patch.object(mod.arxiv, "Client", FakeClient):
        yield


@contextmanager
def _exa_transport(scenario: str):
    import exa_py

    class FakeExa:
        def __init__(self, api_key=None, **kwargs):
            self.api_key = api_key

        def search(self, query, **kwargs):
            if scenario == "timeout":
                raise requests.Timeout("timed out")
            if scenario in ("http_500", "http_429"):
                raise _http_error(int(scenario.split("_")[1]))
            if scenario == "empty":
                return SimpleNamespace(results=[])
            return SimpleNamespace(
                results=[SimpleNamespace(url="https://example.test/1", text="body")]
            )

    with patch.object(exa_py, "Exa", FakeExa):
        yield


@contextmanager
def _pubmed_transport(scenario: str):
    mod = importlib.import_module("gpt_researcher.retrievers.pubmed_central.pubmed_central")
    xml = (
        "<article><article-title>Paper</article-title>"
        "<abstract><p>Abstract text</p></abstract>"
        "<body><p>Body text</p></body></article>"
    )

    def fake_get(url, **kwargs):
        if "esearch" in url:
            if scenario == "timeout":
                raise requests.Timeout("timed out")
            if scenario in ("http_500", "http_429"):
                return FakeResponse(int(scenario.split("_")[1]), {"error": "boom"})
            if scenario == "empty":
                return FakeResponse(200, {"esearchresult": {"idlist": []}})
            return FakeResponse(200, {"esearchresult": {"idlist": ["PMC1"]}})
        return FakeResponse(200, None, text=xml)

    with patch.object(mod.requests, "get", side_effect=fake_get):
        yield


_MCP_SCENARIO = {"value": "ok"}


class _FakeStreamer:
    async def stream_stage_start(self, *args, **kwargs):
        pass

    async def stream_warning(self, *args, **kwargs):
        pass

    async def stream_error(self, *args, **kwargs):
        pass

    async def stream_log(self, *args, **kwargs):
        pass

    def stream_log_sync(self, *args, **kwargs):
        pass

    async def stream_research_results(self, *args, **kwargs):
        pass


class _FakeClientManager:
    async def get_all_tools(self):
        return [{"name": "t"}]

    async def close_client(self):
        pass


class _FakeToolSelector:
    async def select_relevant_tools(self, query, all_tools, max_tools=3):
        return [{"name": "t"}]


class _FakeMCPResearcher:
    async def conduct_research_with_tools(self, query, tools):
        scenario = _MCP_SCENARIO["value"]
        if scenario == "timeout":
            raise TimeoutError("timed out")
        if scenario in ("http_500", "http_429"):
            raise _http_error(int(scenario.split("_")[1]))
        if scenario == "empty":
            return []
        return [{"title": "t", "href": "https://mcp.test/1", "body": "b"}]


@contextmanager
def _mcp_transport(scenario: str):
    _MCP_SCENARIO["value"] = scenario
    try:
        yield
    finally:
        _MCP_SCENARIO["value"] = "ok"


def _build_mcp(cls, configs=None):
    retriever = cls.__new__(cls)
    retriever.query = "q"
    retriever.headers = {}
    retriever.query_domains = []
    retriever.websocket = None
    retriever.researcher = None
    retriever.mcp_configs = [{"name": "fake"}] if configs is None else configs
    retriever.cfg = SimpleNamespace()
    retriever.client_manager = _FakeClientManager()
    retriever.tool_selector = _FakeToolSelector()
    retriever.mcp_researcher = _FakeMCPResearcher()
    retriever.streamer = _FakeStreamer()
    retriever._all_tools_cache = None
    return retriever


def _optional_reason(module_name: str, package_name: str) -> str | None:
    if importlib.util.find_spec(package_name) is None:
        return f"未测：可选依赖 {package_name} 未安装"
    return None


CONTRACT_CASES: dict[str, Case] = {
    "arxiv": Case(_arxiv_transport, unavailable=_optional_reason("arxiv", "arxiv")),
    "bing": _requests_case(
        "gpt_researcher.retrievers.bing.bing",
        "get",
        {"webPages": {"value": [{"name": "t", "url": "https://example.test/1", "snippet": "s"}]}},
        {"webPages": {"value": []}},
        text=True,
    ),
    "bocha": _requests_case(
        "gpt_researcher.retrievers.bocha.bocha",
        "post",
        {"data": {"webPages": {"value": [{"name": "t", "url": "https://example.test/1", "snippet": "s"}]}}},
        {"data": {"webPages": {"value": []}}},
    ),
    "brave": _requests_case(
        "gpt_researcher.retrievers.brave.brave",
        "get",
        {"web": {"results": [{"url": "https://example.test/1", "title": "t", "description": "s"}]}},
        {"web": {"results": []}},
    ),
    "crw": _requests_case(
        "gpt_researcher.retrievers.crw.crw",
        "post",
        {"success": True, "data": [{"url": "https://example.test/1", "markdown": "body"}]},
        {"success": True, "data": []},
    ),
    "custom": _requests_case(
        "gpt_researcher.retrievers.custom.custom",
        "get",
        [{"url": "https://example.test/1", "raw_content": "body"}],
        [],
    ),
    "duckduckgo": Case(_duckduckgo_transport, unavailable=_optional_reason("duckduckgo", "ddgs")),
    "exa": Case(_exa_transport, unavailable=_optional_reason("exa", "exa_py")),
    "getxapi": Case(
        _urllib_transport(
            "gpt_researcher.retrievers.getxapi.getxapi",
            {"tweets": [{"author": {"userName": "u"}, "text": "hello", "id": "1"}]},
            {"tweets": []},
        )
    ),
    "google": _requests_case(
        "gpt_researcher.retrievers.google.google",
        "get",
        {"items": [{"title": "t", "link": "https://example.test/1", "snippet": "s"}]},
        {"items": []},
        text=True,
    ),
    "groundroute": _requests_case(
        "gpt_researcher.retrievers.groundroute.groundroute",
        "post",
        {"results": [{"url": "https://example.test/1", "content": "body"}]},
        {"results": []},
    ),
    "mcp": Case(_mcp_transport, build=_build_mcp),
    "openalex": _requests_case(
        "gpt_researcher.retrievers.openalex.openalex",
        "get",
        {"results": [{"title": "Paper", "id": "https://openalex.org/W1", "abstract_inverted_index": {"hello": [0]}}]},
        {"results": []},
    ),
    "pubmed_central": Case(_pubmed_transport),
    "searchapi": _requests_case(
        "gpt_researcher.retrievers.searchapi.searchapi",
        "get",
        {"organic_results": [{"title": "t", "link": "https://example.test/1", "snippet": "s"}]},
        {"organic_results": []},
    ),
    "searx": _requests_case(
        "gpt_researcher.retrievers.searx.searx",
        "get",
        {"results": [{"url": "https://example.test/1", "content": "body"}]},
        {"results": []},
    ),
    "semantic_scholar": _requests_case(
        "gpt_researcher.retrievers.semantic_scholar.semantic_scholar",
        "get",
        {"data": [{
            "title": "Paper",
            "isOpenAccess": True,
            "openAccessPdf": {"url": "https://example.test/1.pdf"},
            "abstract": "abs",
        }]},
        {"data": []},
    ),
    "serpapi": _requests_case(
        "gpt_researcher.retrievers.serpapi.serpapi",
        "get",
        {"organic_results": [{"title": "t", "link": "https://example.test/1", "snippet": "s"}]},
        {},
    ),
    "serper": _requests_case(
        "gpt_researcher.retrievers.serper.serper",
        "request",
        {"organic": [{"title": "t", "link": "https://example.test/1", "snippet": "s"}]},
        {"organic": []},
        text=True,
    ),
    "tavily": _requests_case(
        "gpt_researcher.retrievers.tavily.tavily_search",
        "post",
        {"results": [{"url": "https://example.test/1", "content": "body"}]},
        {"results": []},
    ),
    "xquik": Case(
        _urllib_transport(
            "gpt_researcher.retrievers.xquik.xquik",
            {"tweets": [{"author": {"username": "u"}, "text": "hello", "id": "1"}]},
            {"tweets": []},
        )
    ),
}


# 逐源码核对：构造时校验必填配置的检索器与对应环境变量。
# 无必填配置：arxiv、duckduckgo、openalex、pubmed_central、semantic_scholar、crw
# （crw 的 CRW_API_KEY 可省略，用于自托管；有现有测试钉住缺失不报错）。
# mcp 没有环境变量契约，用假实例单测（没有配置 → 未配置）。
REQUIRES_CONFIG: dict[str, str] = {
    "bing": "BING_API_KEY",
    "bocha": "BOCHA_API_KEY",
    "brave": "BRAVE_API_KEY",
    "custom": "RETRIEVER_ENDPOINT",
    "exa": "EXA_API_KEY",
    "getxapi": "GETXAPI_API_KEY",
    "google": "GOOGLE_API_KEY",
    "groundroute": "GROUNDROUTE_API_KEY",
    "searchapi": "SEARCHAPI_API_KEY",
    "searx": "SEARX_URL",
    "serpapi": "SERPAPI_API_KEY",
    "serper": "SERPER_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "xquik": "XQUIK_API_KEY",
}
