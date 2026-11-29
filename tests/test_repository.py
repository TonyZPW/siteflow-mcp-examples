from __future__ import annotations

import ast
import json
import os
import re
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MCP_URL = "https://siteflow.vip/mcp"
LIVE_API_KEY = os.environ.get("SITEFLOW_API_KEY", "").strip()
EXPECTED_TOOLS = {
    "list_cities",
    "search_locations",
    "analyze_place",
    "score_site",
    "rank_sites",
    "compare_places",
    "get_place_context",
    "create_report",
}
TOOL_CALLS = {
    "list_cities": {"country": "England", "limit": 1},
    "search_locations": {"query": "W1F 8TH"},
    "analyze_place": {"city_id": "e09000033", "point": {"lat": 51.5205, "lon": -0.1518}},
    "score_site": {
        "city_id": "e09000033",
        "business_type": "cafe",
        "point": {"lat": 51.5205, "lon": -0.1518},
        "radius_m": 500,
    },
    "rank_sites": {"city_id": "e09000033", "business_type": "cafe", "top": 1},
    "compare_places": {
        "city_id": "e09000033",
        "places": [
            {"lat": 51.5205, "lon": -0.1518, "label": "Marylebone"},
            {"lat": 51.5142, "lon": -0.1432, "label": "Soho"},
        ],
    },
    "get_place_context": {"city_id": "e09000033", "point": {"lat": 51.5205, "lon": -0.1518}},
    "create_report": {
        "city_id": "e09000033",
        "point": {"lat": 51.5205, "lon": -0.1518},
        "label": "Repository smoke test",
        "format": "markdown",
    },
}


def load_json(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class RepositoryContractTests(unittest.TestCase):
    def test_registry_manifest_uses_canonical_remote(self) -> None:
        manifest = load_json("server.json")
        self.assertEqual(manifest["name"], "vip.siteflow/uk-commercial-location")
        self.assertEqual(manifest["title"], "SiteFlow UK")
        self.assertEqual(manifest["version"], "1.0.1")
        self.assertEqual(manifest["repository"]["url"], "https://github.com/TonyZPW/siteflow-mcp-examples")
        self.assertEqual(manifest["remotes"], [{
            "type": "streamable-http",
            "url": MCP_URL,
            "headers": [{
                "name": "Authorization",
                "description": "Direct Bearer key (Bearer YOUR_SITEFLOW_API_KEY) or OAuth 2.1 + PKCE via /.well-known/oauth-protected-resource.",
                "isRequired": False,
                "isSecret": True,
            }],
        }])

    def test_readme_declares_each_supported_tool_once(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        documented = re.findall(r"^\| `([a-z_]+)` \|", readme, flags=re.MULTILINE)
        self.assertEqual(set(documented), EXPECTED_TOOLS)
        self.assertEqual(len(documented), len(EXPECTED_TOOLS))
        for tool in EXPECTED_TOOLS:
            with self.subTest(tool=tool):
                self.assertIn(tool, TOOL_CALLS)
        self.assertNotIn("get_catchment", readme)
        self.assertNotIn("get_mobility_links", readme)
        self.assertNotIn("glama.ai/mcp/connectors/vip.siteflow/site-flow-uk", readme)

    def test_m8ven_badge_uses_the_canonical_listing(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "[![M8ven Score](https://m8ven.ai/badge/mcp/tonyzpw/siteflow-mcp-examples)]"
            "(https://m8ven.ai/mcp/tonyzpw/siteflow-mcp-examples?s=readme)",
            readme,
        )
        self.assertNotIn("tonyzpw-siteflow-mcp-examples-3wexkq", readme)

    def test_client_examples_use_the_declared_score_tool(self) -> None:
        python_source = (ROOT / "examples/mcp_client.py").read_text(encoding="utf-8")
        ast.parse(python_source)
        self.assertIn('"name": "score_site"', python_source)
        self.assertIn('"city_id": "e09000033"', python_source)
        node_source = (ROOT / "examples/mcp_client.mjs").read_text(encoding="utf-8")
        self.assertIn('name: "score_site"', node_source)
        self.assertIn('city_id: "e09000033"', node_source)

    def test_client_configs_share_endpoint_and_keep_keys_out_of_git(self) -> None:
        cursor = load_json("configs/cursor_mcp.json")["mcpServers"]["siteflow-uk"]
        self.assertEqual(cursor["url"], MCP_URL)
        self.assertEqual(cursor["headers"]["Authorization"], "Bearer YOUR_SITEFLOW_API_KEY")
        vscode = load_json("configs/vscode_mcp.json")
        server = vscode["servers"]["siteflow-uk"]
        self.assertEqual(server["type"], "http")
        self.assertEqual(server["url"], MCP_URL)
        self.assertEqual(server["headers"]["Authorization"], "Bearer ${input:siteflow_api_key}")
        self.assertEqual(vscode["inputs"][0]["id"], "siteflow_api_key")
        self.assertTrue(vscode["inputs"][0]["password"])

    def test_glama_manifest_identifies_the_repository_owner(self) -> None:
        self.assertEqual(load_json("glama.json")["maintainers"], ["TonyZPW"])


@unittest.skipUnless(
    os.environ.get("SITEFLOW_RUN_LIVE_TESTS") == "1" and LIVE_API_KEY,
    "Set SITEFLOW_RUN_LIVE_TESTS=1 and SITEFLOW_API_KEY to run live tool calls.",
)
class LiveToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api_key = LIVE_API_KEY
        self.request_id = 0
        self.protocol_version = None

    def rpc(self, method: str, params: dict | None = None, *, notify: bool = False) -> dict | None:
        request_id = None if notify else self.request_id + 1
        if request_id is not None:
            self.request_id = request_id
        payload = {"jsonrpc": "2.0", "method": method}
        if request_id is not None:
            payload["id"] = request_id
        if params is not None:
            payload["params"] = params
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        request = urllib.request.Request(
            os.environ.get("SITEFLOW_MCP_URL", MCP_URL),
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
            content_type = response.headers.get("Content-Type", "")
        if not raw.strip():
            return None
        if "text/event-stream" not in content_type:
            return json.loads(raw)
        normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
        for event in normalized.split("\n\n"):
            data = "\n".join(
                line[5:].strip() for line in event.splitlines() if line.startswith("data:")
            )
            if not data:
                continue
            message = json.loads(data)
            if notify or message.get("id") == request_id:
                return message
        raise AssertionError("No matching JSON-RPC response in the event stream")

    def assert_meaningful_result(self, name: str, result: dict) -> None:
        data = result.get("structuredContent")
        self.assertIsInstance(data, dict)
        self.assertTrue(data)
        if name == "list_cities":
            self.assertGreaterEqual(data["total"], 1)
            self.assertEqual(len(data["cities"]), 1)
            self.assertEqual(data["cities"][0]["country"], "England")
        elif name == "search_locations":
            self.assertEqual(data["status"], "ok")
            self.assertTrue(data["candidates"])
            candidate = data["candidates"][0]
            self.assertIsInstance(candidate["lat"], (int, float))
            self.assertIsInstance(candidate["lon"], (int, float))
            self.assertTrue(candidate["city_id"])
        elif name == "analyze_place":
            hours = data["hours_weekday"]
            self.assertEqual(len(hours), 24)
            self.assertGreater(max(hours), 0)
        elif name == "score_site":
            self.assertIsInstance(data["composite"], (int, float))
            self.assertGreaterEqual(data["composite"], 0)
            self.assertLessEqual(data["composite"], 100)
        elif name == "rank_sites":
            self.assertEqual(len(data["candidates"]), 1)
            self.assertIsInstance(data["candidates"][0]["composite"], (int, float))
        elif name == "compare_places":
            self.assertEqual(len(data["places"]), 2)
            for place in data["places"]:
                self.assertNotIn("input_error", place)
                self.assertIn("lat", place["point"])
                self.assertIn("lon", place["point"])
        elif name == "get_place_context":
            self.assertIsInstance(data["details"], dict)
            self.assertTrue(data["details"])
        elif name == "create_report":
            self.assertEqual(data["status"], "ready")
            self.assertTrue(data["id"])
            self.assertTrue(data["expires_at"])
            self.assertTrue(data["download_url"].startswith("https://siteflow.vip/api/v1/reports/"))

    def test_every_declared_tool_is_callable(self) -> None:
        initialized = self.rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "clientInfo": {"name": "siteflow-repository-tests", "version": "1.0.0"},
            "capabilities": {},
        })
        self.assertEqual(initialized["result"]["serverInfo"]["name"], "SiteFlow UK")
        self.protocol_version = initialized["result"]["protocolVersion"]
        self.rpc("notifications/initialized", notify=True)
        listed = self.rpc("tools/list")
        self.assertEqual({tool["name"] for tool in listed["result"]["tools"]}, EXPECTED_TOOLS)
        for name, arguments in TOOL_CALLS.items():
            with self.subTest(tool=name):
                response = self.rpc("tools/call", {"name": name, "arguments": arguments})
                self.assertNotIn("error", response)
                self.assertFalse(response["result"].get("isError", False), response["result"])
                self.assert_meaningful_result(name, response["result"])


if __name__ == "__main__":
    unittest.main()
