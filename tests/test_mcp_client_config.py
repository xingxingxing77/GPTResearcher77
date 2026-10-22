#!/usr/bin/env python3
"""
MCPClientManager.convert_configs_to_langchain_format 的单元测试。

覆盖一个死分支 bug 的回归：HTTP/websocket 传输的 connection_headers
被静默丢弃，因为判断处检查的是从未设置的
server_config["connection_type"]，而不是 transport。
"""

import unittest

from gpt_researcher.mcp.client import MCPClientManager


class TestConvertConfigsHeaders(unittest.TestCase):
    def test_headers_forwarded_for_streamable_http(self):
        configs = [{
            "name": "my_server",
            "connection_url": "https://mcp.example.com",
            "connection_type": "streamable_http",
            "connection_headers": {"Authorization": "Bearer TOKEN"},
        }]
        result = MCPClientManager(configs).convert_configs_to_langchain_format()
        server = result["my_server"]
        self.assertEqual(server["transport"], "streamable_http")
        self.assertEqual(server["headers"], {"Authorization": "Bearer TOKEN"})

    def test_headers_forwarded_for_websocket(self):
        configs = [{
            "name": "ws_server",
            "connection_url": "wss://mcp.example.com",
            "connection_headers": {"Authorization": "Bearer WS"},
        }]
        result = MCPClientManager(configs).convert_configs_to_langchain_format()
        server = result["ws_server"]
        self.assertEqual(server["transport"], "websocket")
        self.assertEqual(server["headers"], {"Authorization": "Bearer WS"})

    def test_no_headers_when_not_provided(self):
        configs = [{
            "name": "plain",
            "connection_url": "https://mcp.example.com",
        }]
        result = MCPClientManager(configs).convert_configs_to_langchain_format()
        self.assertNotIn("headers", result["plain"])


if __name__ == "__main__":
    unittest.main()
