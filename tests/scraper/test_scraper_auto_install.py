"""计划 107 任务 6：抓取器缺依赖不再自动安装（默认）。"""

from __future__ import annotations

import importlib.util
import subprocess

import pytest

from gpt_researcher.scraper.scraper import Scraper, ScraperDependencyMissing


class FakePool:
    pass


def test_missing_dependency_raises_instead_of_installing(monkeypatch):
    monkeypatch.setenv("SCRAPER_AUTO_INSTALL", "false")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: False)
    monkeypatch.setattr(subprocess, "check_call", lambda *a, **k: pytest.fail("不应安装"))
    with pytest.raises(ScraperDependencyMissing) as exc:
        Scraper(["https://x.test/a"], "ua", "firecrawl", worker_pool=FakePool())
    assert "firecrawl" in str(exc.value) and "firecrawl-py" in str(exc.value)


def test_switch_restores_auto_install(monkeypatch):
    monkeypatch.setenv("SCRAPER_AUTO_INSTALL", "true")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: False)
    called = []
    monkeypatch.setattr(subprocess, "check_call", lambda *a, **k: called.append(a))
    Scraper(["https://x.test/a"], "ua", "firecrawl", worker_pool=FakePool())
    assert called and called[0][0][-1] == "firecrawl-py"


def test_tavily_extract_missing_mentions_package_name(monkeypatch):
    monkeypatch.setenv("SCRAPER_AUTO_INSTALL", "false")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: False)
    with pytest.raises(ScraperDependencyMissing) as exc:
        Scraper(["https://x.test/a"], "ua", "tavily_extract", worker_pool=FakePool())
    assert "tavily-python" in str(exc.value)


def test_default_switch_is_false(monkeypatch):
    monkeypatch.delenv("SCRAPER_AUTO_INSTALL", raising=False)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: False)
    with pytest.raises(ScraperDependencyMissing):
        Scraper(["https://x.test/a"], "ua", "firecrawl", worker_pool=FakePool())
