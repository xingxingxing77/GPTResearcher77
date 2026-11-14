import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "gpt_researcher" / "retrievers" / "groundroute" / "groundroute.py"


def _load():
    requests_mod = types.ModuleType("requests")
    requests_mod.post = MagicMock()
    sys.modules["requests"] = requests_mod
    for key in list(sys.modules):
        if "groundroute.groundroute" in key:
            sys.modules.pop(key, None)
    spec = importlib.util.spec_from_file_location(
        "gpt_researcher.retrievers.groundroute.groundroute_testmod", MODULE_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    with patch.dict(os.environ, {"GROUNDROUTE_API_KEY": "k"}):
        spec.loader.exec_module(mod)
    return mod, requests_mod


class GroundRouteMalformedTests(unittest.TestCase):
    def setUp(self):
        # _load() 会替换 sys.modules["requests"]；测试结束后恢复，避免污染后续测试。
        self._saved = {k: v for k, v in sys.modules.items() if k.startswith("gpt_researcher")}
        self._saved["requests"] = sys.modules.get("requests")

    def tearDown(self):
        for key in [k for k in sys.modules if k.startswith("gpt_researcher") and k not in self._saved]:
            sys.modules.pop(key, None)
        for key, mod in self._saved.items():
            if mod is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = mod

    def test_skips_missing_url(self):
        mod, requests_mod = _load()
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {
            "results": [
                {"url": "https://a.example", "content": "A"},
                {"content": "no url"},
                "bad",
                {"link": "https://b.example", "snippet": "B"},
            ]
        }
        requests_mod.post.return_value = resp
        with patch.dict(os.environ, {"GROUNDROUTE_API_KEY": "k"}):
            out = mod.GroundRouteSearch("q").search(max_results=10)
        self.assertEqual(
            out,
            [
                {"href": "https://a.example", "body": "A"},
                {"href": "https://b.example", "body": "B"},
            ],
        )

    def test_error_returns_empty(self):
        mod, requests_mod = _load()
        requests_mod.post.side_effect = Exception("boom")
        with patch.dict(os.environ, {"GROUNDROUTE_API_KEY": "k"}):
            self.assertEqual(mod.GroundRouteSearch("q").search(), [])


if __name__ == "__main__":
    unittest.main()
