from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import server

ROOT = Path(__file__).resolve().parent.parent


class TestMcpProtocol(unittest.TestCase):
    def test_notifications_produce_no_response(self) -> None:
        self.assertIsNone(
            server.handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        self.assertIsNone(
            server.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}
            )
        )

    def test_initialize_and_ping_and_camelcase_schemas(self) -> None:
        init = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25", "capabilities": {}},
            }
        )
        assert init is not None
        res = init["result"]
        self.assertEqual(res["protocolVersion"], "2025-11-25")
        self.assertEqual(res["capabilities"], {"tools": {}, "resources": {}})
        self.assertEqual(res["serverInfo"]["name"], "trajectory")

        ping = server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        assert ping is not None
        self.assertEqual(ping["result"], {})

        res_list = server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        assert res_list is not None
        r0 = res_list["result"]["resources"][0]
        self.assertEqual(r0["uri"], server.APP_URI)
        self.assertEqual(r0["mimeType"], server.APP_MIME)
        self.assertEqual(r0["_meta"], server.RESOURCE_META)

        res_read = server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": server.APP_URI}}
        )
        assert res_read is not None
        c0 = res_read["result"]["contents"][0]
        self.assertEqual(c0["mimeType"], server.APP_MIME)
        self.assertEqual(c0["_meta"], server.RESOURCE_META)
        self.assertIn("Content-Security-Policy", c0["text"])

        res_tpl = server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 5, "method": "resources/templates/list"}
        )
        assert res_tpl is not None
        self.assertEqual(res_tpl["result"], {"resourceTemplates": []})

    def test_strict_type_validation_and_error_codes(self) -> None:
        unknown_method = server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 10, "method": "nonexistent/method"}
        )
        assert unknown_method is not None
        self.assertEqual(unknown_method["error"]["code"], -32601)

        unknown_tool = server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}
        )
        assert unknown_tool is not None
        self.assertEqual(unknown_tool["error"]["code"], -32602)

        bool_as_int = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "app_get_step_detail",
                    "arguments": {
                        "conversation_id": "12345678-1234-1234-1234-123456789abc",
                        "step_index": True,
                    },
                },
            }
        )
        assert bool_as_int is not None
        self.assertEqual(bool_as_int["error"]["code"], -32602)

        bad_bool = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "app_list_sessions", "arguments": {"force_titles": "yes"}},
            }
        )
        assert bad_bool is not None
        self.assertEqual(bad_bool["error"]["code"], -32602)

        bad_uri = server.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 14, "method": "resources/read", "params": {"uri": "ui://other/x.html"}}
        )
        assert bad_uri is not None
        self.assertEqual(bad_uri["error"]["code"], -32002)

        unknown_param = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "open_trajectory", "arguments": {"unexpected": 1}},
            }
        )
        assert unknown_param is not None
        self.assertEqual(unknown_param["error"]["code"], -32602)

        bad_enum = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 16,
                "method": "tools/call",
                "params": {"name": "app_list_sessions", "arguments": {"source": "invalid"}},
            }
        )
        assert bad_enum is not None
        self.assertEqual(bad_enum["error"]["code"], -32602)

        bad_limit = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 17,
                "method": "tools/call",
                "params": {"name": "app_list_sessions", "arguments": {"limit": 999}},
            }
        )
        assert bad_limit is not None
        self.assertEqual(bad_limit["error"]["code"], -32602)

        bad_export_fmt = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 18,
                "method": "tools/call",
                "params": {
                    "name": "app_export_trajectory",
                    "arguments": {
                        "conversation_id": "12345678-1234-1234-1234-123456789abc",
                        "export_format": "xml",
                    },
                },
            }
        )
        assert bad_export_fmt is not None
        self.assertEqual(bad_export_fmt["error"]["code"], -32602)

        long_query = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 19,
                "method": "tools/call",
                "params": {
                    "name": "app_search_trajectory",
                    "arguments": {
                        "conversation_id": "12345678-1234-1234-1234-123456789abc",
                        "query": "a" * 513,
                    },
                },
            }
        )
        assert long_query is not None
        self.assertEqual(long_query["error"]["code"], -32602)

        huge_steps = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "app_export_trajectory",
                    "arguments": {
                        "conversation_id": "12345678-1234-1234-1234-123456789abc",
                        "step_indices": list(range(50001)),
                    },
                },
            }
        )
        assert huge_steps is not None
        self.assertEqual(huge_steps["error"]["code"], -32602)

        bool_id = server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": True, "method": "ping"})
        assert bool_id is not None
        self.assertEqual(bool_id["error"]["code"], -32600)
        self.assertIsNone(bool_id["id"])

        obj_id = server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"})
        assert obj_id is not None
        self.assertEqual(obj_id["error"]["code"], -32600)

        null_limit = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {"name": "app_list_sessions", "arguments": {"limit": None}},
            }
        )
        assert null_limit is not None
        self.assertEqual(null_limit["error"]["code"], -32602)

        null_lang = server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": "app_export_trajectory",
                    "arguments": {"conversation_id": "12345678-1234-1234-1234-123456789abc", "lang": None},
                },
            }
        )
        assert null_lang is not None
        self.assertEqual(null_lang["error"]["code"], -32602)

        with mock.patch.object(server, "_dispatch_tool", side_effect=RuntimeError("C:/secret/local/path")):
            internal_err = server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 23,
                    "method": "tools/call",
                    "params": {"name": "app_list_sessions", "arguments": {}},
                }
            )
            assert internal_err is not None
            self.assertEqual(internal_err["error"]["code"], -32603)
            self.assertNotIn("secret", internal_err["error"]["message"])
            self.assertEqual(internal_err["error"]["message"], "Internal server error")

    def test_stdio_subprocess_roundtrip(self) -> None:
        huge_int_rpc = '{"jsonrpc":"2.0","id":9,"method":"ping","params":{"x":' + ("9" * 4500) + "}}"
        requests = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            "not valid json",
            huge_int_rpc,
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}),
        ]
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "src.server"],
            cwd=str(ROOT),
            input=("\n".join(requests) + "\n").encode("utf-8"),
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(proc.stderr, b"")
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(lines), 5)
        parsed = [json.loads(ln) for ln in lines]
        self.assertEqual(parsed[0]["id"], 1)
        self.assertEqual(parsed[1]["id"], 2)
        self.assertEqual(len(parsed[1]["result"]["tools"]), 6)
        self.assertEqual(parsed[2]["error"]["code"], -32700)
        self.assertEqual(parsed[3]["error"]["code"], -32700)
        self.assertEqual(parsed[4]["id"], 3)
        self.assertEqual(parsed[4]["result"], {})

    def test_unchanged_response_reports_pending_stale(self) -> None:
        cid = "72727272-7272-7272-7272-727272727272"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            tp.parent.mkdir(parents=True)
            tp.write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "Hi"}) + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                r1 = server.app_get_trajectory(cid)
                etag = r1["structuredContent"]["etag"]
                r_fresh = server.app_get_trajectory(cid, if_none_match=etag)
                self.assertTrue(r_fresh["structuredContent"]["unchanged"])
                self.assertFalse(r_fresh["structuredContent"]["pending_stale"])

                old_ts = 1_700_000_000.0
                os.utime(tp, (old_ts, old_ts))
                r2 = server.app_get_trajectory(cid)
                etag_old = r2["structuredContent"]["etag"]
                r_stale = server.app_get_trajectory(cid, if_none_match=etag_old)
                self.assertTrue(r_stale["structuredContent"]["unchanged"])
                self.assertTrue(r_stale["structuredContent"]["pending_stale"])


if __name__ == "__main__":
    unittest.main()
