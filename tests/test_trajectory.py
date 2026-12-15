from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import server, trajectory


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")


class TestTrajectory(unittest.TestCase):
    def setUp(self) -> None:
        trajectory.clear_caches()

    def test_jsonl_ignores_malformed_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            p.write_text('{"step_index":0,"type":"USER_INPUT"}\nnot-json\n\n[1,2,3]\n{"step_index":1,"type":"ERROR_MESSAGE"}\n', encoding="utf-8")
            entries = trajectory.load_jsonl(p)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["step_index"], 0)
            self.assertEqual(entries[1]["step_index"], 1)

    def test_tool_pairing_with_interleaved_non_generic_and_out_of_order_parallel(self) -> None:
        entries = [
            {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Run tools</USER_REQUEST>"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": '"pytest"'}},
                    {"name": "read_file", "args": {"Path": '"/tmp/a.py"'}},
                ],
            },
            {"step_index": 2, "type": "SYSTEM_MESSAGE", "content": "Notice"},
            {
                "step_index": 3,
                "type": "GENERIC",
                "content": "Created At: 2026-12-08T10:00:01Z\nCompleted At: 2026-12-08T10:00:02Z\nShowing lines 1-10 of 10\n1: print(1)",
            },
            {"step_index": 4, "type": "ERROR_MESSAGE", "error": "Interleaved warning"},
            {
                "step_index": 5,
                "type": "GENERIC",
                "content": "Created At: 2026-12-08T10:00:01Z\nCompleted At: 2026-12-08T10:00:04Z\nCommand exited with code 1.\n\nCommand output:\nFAIL",
            },
        ]
        paired = trajectory._pair_planner_tools(entries)
        self.assertEqual(paired[3]["name"], "read_file")
        self.assertEqual(paired[5]["name"], "run_command")

    def test_bash_and_pwsh_exit_code_in_trajectory_and_detail(self) -> None:
        cid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(
                tp,
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Test shell</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:00Z",
                        "model": "gemini-4-neon",
                        "input_tokens": 1000,
                        "cache_read_tokens": 3000,
                        "output_tokens": 120,
                        "tool_calls": [
                            {"name": "bash", "args": {"command": '"exit 1"'}},
                            {"name": "pwsh", "args": {"CommandLine": '"exit 2"'}},
                        ],
                    },
                    {
                        "step_index": 2,
                        "type": "GENERIC",
                        "created_at": "2026-12-08T10:00:02Z",
                        "content": "Created At: 2026-12-08T10:00:02Z\nCompleted At: 2026-12-08T10:00:03Z\nCommand exited with code 1.\n\nCommand output:\nboom",
                    },
                    {
                        "step_index": 3,
                        "type": "GENERIC",
                        "created_at": "2026-12-08T10:00:02Z",
                        "content": "Created At: 2026-12-08T10:00:02Z\nCompleted At: 2026-12-08T10:00:05Z\nCommand exited with code 2.\n\nCommand output:\npwsh boom",
                    },
                ],
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                traj = trajectory.build_trajectory(cid, check_file_exists=False)
                self.assertEqual(traj["errors_count"], 2)
                self.assertEqual(traj["turns"][0]["errors"], 2)
                tool_rows = [r for r in traj["rows"] if r["kind"] == "tool"]
                self.assertEqual(tool_rows[0]["exit_code"], 1)
                self.assertTrue(tool_rows[0]["is_error"])
                self.assertEqual(tool_rows[1]["exit_code"], 2)
                self.assertTrue(tool_rows[1]["is_error"])

                det = trajectory.get_step_detail(cid, 2, check_file_exists=False)
                self.assertEqual(det["command_info"]["exit_code"], 1)
                self.assertEqual(det["command_info"]["command"], "exit 1")
                self.assertEqual(det["command_info"]["output"], "boom")

                tsum = traj["token_summary"]
                self.assertEqual(tsum["input_tokens"], 1000)
                self.assertEqual(tsum["cache_read_tokens"], 3000)
                self.assertEqual(tsum["output_tokens"], 120)
                self.assertEqual(tsum["cache_hit_pct"], 75.0)
                self.assertEqual(tsum["last_cache_hit_pct"], 75.0)
                self.assertEqual(tsum["last_input_tokens"], 1000)
                self.assertEqual(tsum["last_cache_read_tokens"], 3000)
                self.assertIsNotNone(tsum["last_model_ts"])
                self.assertEqual(tsum["context_peak_tokens"], 4000)
                self.assertEqual(tsum["context_window_max"], 512_000)
                self.assertEqual(tsum["context_limit_source"], "default")
                self.assertFalse(tsum["context_compacted_pending"])
                self.assertNotIn("estimated_cost_usd", tsum)
                self.assertNotIn("cost_usd", traj["turns"][0])
                asst_row = next(r for r in traj["rows"] if r["kind"] == "assistant")
                self.assertNotIn("cost_usd", asst_row["tokens"])
                self.assertEqual(trajectory._estimate_context_window("claude-sonnet"), 200_000)
                self.assertEqual(trajectory._estimate_context_window("custom-model"), 128_000)

    def test_diff_blocks_cover_all_edit_and_write_tools(self) -> None:
        b1 = trajectory._build_diff_blocks(
            {"TargetContent": "old line\nkeep", "ReplacementContent": "new line\nkeep"},
            tool_name="replace_file_content",
        )
        self.assertEqual(len(b1), 1)
        self.assertEqual(b1[0]["added"], 1)
        self.assertEqual(b1[0]["removed"], 1)

        b2 = trajectory._build_diff_blocks(
            {
                "ReplacementChunks": [
                    {"TargetContent": "a", "ReplacementContent": "b"},
                    {"TargetContent": "c", "ReplacementContent": "d\ne"},
                ]
            },
            tool_name="multi_replace_file_content",
        )
        self.assertEqual(len(b2), 2)
        self.assertEqual(b2[1]["added"], 2)

        b3 = trajectory._build_diff_blocks({"Content": "line1\nline2\nline3"}, tool_name="write_file")
        self.assertEqual(len(b3), 1)
        self.assertTrue(b3[0]["is_new_file"])
        self.assertEqual(b3[0]["added"], 3)
        self.assertEqual(b3[0]["removed"], 0)

    def test_subagents_swarms_workflows_and_error_count_consistency(self) -> None:
        parent = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        child_sub = "cccccccc-cccc-cccc-cccc-cccccccccccc"
        child_sw1 = "dddddddd-dddd-dddd-dddd-dddddddddddd"
        child_sw2 = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
        child_wf = "ffffffff-ffff-ffff-ffff-ffffffffffff"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_jsonl(
                brain / child_sub / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "sub task"},
                    {"step_index": 1, "type": "ERROR_MESSAGE", "error": "child failure"},
                ],
            )
            _write_jsonl(
                brain / child_sw1 / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "content": "worker 1"}],
            )
            _write_jsonl(
                brain / child_sw2 / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "content": "worker 2"}],
            )
            _write_jsonl(
                brain / child_wf / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "content": "wf step"}],
            )
            _write_jsonl(
                brain / parent / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Orchestrate</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "tool_calls": [
                            {"name": "invoke_subagent", "args": {"Role": '"Researcher"', "TypeName": '"research"'}},
                            {"name": "swarm", "args": {"action": '"add"', "name": '"worker"'}},
                            {"name": "run_workflow", "args": {"Description": '"Lint pipeline"'}},
                        ],
                    },
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{child_sub}"}}'},
                    {"step_index": 3, "type": "GENERIC", "content": f'Spawned workers conversation://{child_sw1} and conversation://{child_sw2}'},
                    {"step_index": 4, "type": "GENERIC", "content": f'Workflow started {{"conversation_id": "{child_wf}"}}'},
                ],
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                traj = trajectory.build_trajectory(parent, check_file_exists=False)
                sub_rows = [r for r in traj["rows"] if r["kind"] == "subtool"]
                self.assertEqual(len(sub_rows), 3)
                self.assertEqual(sub_rows[0]["child_errors"], 1)
                self.assertEqual(len(sub_rows[1]["subagents"]), 2)
                self.assertEqual(sub_rows[2]["tool_name"], "workflow")
                self.assertEqual(traj["errors_count"], sum(t["errors"] for t in traj["turns"]))
                self.assertEqual(traj["errors_count"], 1)
                inv_stat = next(s for s in traj["tool_stats"] if s["name"] == "invoke_subagent")
                self.assertEqual(inv_stat["errors"], 1)

                listing = trajectory.list_sessions(limit=20)
                listed_ids = [s["conversation_id"] for s in listing["sessions"]]
                self.assertEqual(listed_ids, [parent])

    def test_multi_source_and_etag_unchanged(self) -> None:
        cid_app = "12121212-1212-1212-1212-121212121212"
        cid_cli = "34343434-3434-3434-3434-343434343434"
        with tempfile.TemporaryDirectory() as tmp:
            app_brain = Path(tmp) / "antigravity" / "brain"
            cli_brain = Path(tmp) / "antigravity-cli" / "brain"
            _write_jsonl(
                app_brain / cid_app / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>App task</USER_REQUEST>"}],
            )
            _write_jsonl(
                cli_brain / cid_cli / ".system_generated" / "logs" / "transcript.jsonl",
                [{"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:01:00Z", "content": "<USER_REQUEST>CLI task</USER_REQUEST>"}],
            )
            env_val = f"{app_brain}{os.pathsep}{cli_brain}"
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": env_val}):
                all_res = trajectory.list_sessions(limit=10, source_filter="all")
                self.assertEqual(sorted(all_res["sources_available"]), ["app", "cli"])
                self.assertEqual(len(all_res["sessions"]), 2)

                cli_only = trajectory.list_sessions(limit=10, source_filter="cli")
                self.assertEqual([s["conversation_id"] for s in cli_only["sessions"]], [cid_cli])

                r1 = server.app_get_trajectory(cid_cli)
                etag = r1["structuredContent"]["etag"]
                self.assertFalse(r1["structuredContent"]["unchanged"])

                r2 = server.app_get_trajectory(cid_cli, if_none_match=etag)
                self.assertTrue(r2["structuredContent"]["unchanged"])
                self.assertNotIn("trajectory", r2["structuredContent"])

    def test_etag_tracks_annotations_and_nested_subagents(self) -> None:
        root_cid = "10101010-1010-1010-1010-101010101010"
        lvl1_cid = "20202020-2020-2020-2020-202020202020"
        lvl2_cid = "30303030-3030-3030-3030-303030303030"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "antigravity"
            brain = base / "brain"
            ann = base / "annotations"
            ann.mkdir(parents=True)
            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Root</USER_REQUEST>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"L1"'}}]},
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{lvl1_cid}"}}'},
                ],
            )
            _write_jsonl(
                brain / lvl1_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "L1"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"L2"'}}]},
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{lvl2_cid}"}}'},
                ],
            )
            lvl2_tp = brain / lvl2_cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(lvl2_tp, [{"step_index": 0, "type": "USER_INPUT", "content": "L2"}])

            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                e1, _, _ = trajectory.compute_trajectory_etag(root_cid)
                (ann / f"{root_cid}.pbtxt").write_text('title: "Renamed Title"\n', encoding="utf-8")
                e2, _, _ = trajectory.compute_trajectory_etag(root_cid)
                self.assertNotEqual(e1, e2)

                _write_jsonl(
                    lvl2_tp,
                    [
                        {"step_index": 0, "type": "USER_INPUT", "content": "L2"},
                        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Updated nested step"},
                    ],
                )
                e3, _, _ = trajectory.compute_trajectory_etag(root_cid)
                self.assertNotEqual(e2, e3)

                old_ts = 1_700_000_000.0
                root_tp = brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl"
                lvl1_tp = brain / lvl1_cid / ".system_generated" / "logs" / "transcript.jsonl"
                os.utime(root_tp, (old_ts, old_ts))
                os.utime(lvl1_tp, (old_ts, old_ts))
                traj_live = trajectory.build_trajectory(root_cid, check_file_exists=False)
                self.assertTrue(traj_live["is_live"])

    def test_pbtxt_octal_utf8_and_anchor(self) -> None:
        cid = "40404040-4040-4040-4040-404040404040"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "antigravity"
            ann = root / "annotations"
            ann.mkdir(parents=True)
            (ann / f"{cid}.pbtxt").write_text(
                'subtitle: "Wrong Subtitle"\ntitle: "Audit s\\303\\251curit\\303\\251"\n',
                encoding="utf-8",
            )
            self.assertEqual(trajectory.read_annotation_title(cid, root_dir=root), "Audit sécurité")

    def test_malformed_jsonl_types_preturn_background_tool_stats_and_cache_overwrite(self) -> None:
        cid = "50505050-5050-5050-5050-505050505050"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            many_calls = [{"name": f"custom_tool_{i}", "args": {"x": f'"{i}"'}} for i in range(25)]
            entries = [
                {"step_index": None, "type": "ERROR_MESSAGE", "error": "Pre-turn failure", "created_at": 12345},
                {"step_index": "abc", "type": "PLANNER_RESPONSE", "input_tokens": "bad", "tool_calls": 123},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "tool_calls": [None, {"name": "run_command", "args": {"CommandLine": '"sleep 1"'}}]},
                {"step_index": 3, "type": "GENERIC", "status": "RUNNING", "content": 123},
                {"step_index": 4, "type": "USER_INPUT", "content": "<USER_REQUEST>Many tools</USER_REQUEST>"},
                {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": many_calls},
            ]
            for i in range(25):
                entries.append(
                    {
                        "step_index": 6 + i,
                        "type": "GENERIC",
                        "status": "RUNNING" if i == 0 else "DONE",
                        "content": "Tool is running as a background task" if i == 0 else f"ok {i}",
                    }
                )
            _write_jsonl(tp, entries)
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                traj = trajectory.build_trajectory(cid, check_file_exists=False)
                self.assertEqual(traj["errors_count"], sum(t["errors"] for t in traj["turns"]))
                self.assertGreaterEqual(len(traj["tool_stats"]), 25)
                bg_row = next(r for r in traj["rows"] if r["step_index"] == 6)
                self.assertEqual(bg_row["status"], "DONE")
                det_calls = trajectory.get_step_detail(cid, 5, check_file_exists=False, mask_secrets=False)
                self.assertEqual(det_calls["tool_calls"][0]["args"]["x"], "0")
                srch = trajectory.search_trajectory(cid, "Pre-turn")
                self.assertEqual(srch["total_matches"], 1)

                for rev in range(4):
                    entries.append({"step_index": 40 + rev, "type": "SYSTEM_MESSAGE", "content": f"rev {rev}"})
                    _write_jsonl(tp, entries)
                    trajectory.build_trajectory(cid, check_file_exists=False)
                self.assertEqual(len(trajectory._JSONL_CACHE), 1)
                self.assertEqual(len(trajectory._TRAJ_CACHE), 1)

    def test_infinity_duration_stale_pending_nested_errors_and_app_data_dir(self) -> None:
        cid = "60606060-6060-6060-6060-606060606060"
        lvl1 = "61616161-6161-6161-6161-616161616161"
        lvl2 = "62626262-6262-6262-6262-626262626262"
        with tempfile.TemporaryDirectory() as tmp:
            app_root = Path(tmp) / "custom-antigravity"
            brain = app_root / "brain"
            _write_jsonl(
                brain / lvl2 / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "L2"},
                    {"step_index": 1, "type": "ERROR_MESSAGE", "error": "deep error"},
                ],
            )
            _write_jsonl(
                brain / lvl1 / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "L1"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"L2"'}}]},
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{lvl2}"}}'},
                ],
            )
            tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            tp.parent.mkdir(parents=True)
            tp.write_text(
                "\n".join(
                    [
                        json.dumps({"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Edge</USER_REQUEST>"}),
                        '{"step_index":1,"type":"PLANNER_RESPONSE","created_at":"2026-12-08T10:00:01Z","duration_s":1e309,"output_tokens":50,"tool_calls":[{"name":"invoke_subagent","args":{"Role":"\\"L1\\""}}]}',
                        json.dumps({"step_index": 2, "type": "GENERIC", "created_at": "2026-12-08T10:10:01Z", "content": f'{{"conversationId": "{lvl1}"}}'}),
                        json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "created_at": "2026-12-08T10:10:02Z", "output_tokens": 50, "tool_calls": [{"name": "run_command", "args": {"CommandLine": '"ls"'}}, {"name": "edit_file", "args": {"Path": '"/tmp/a.py"'}}]}),
                        json.dumps({"step_index": 4, "type": "GENERIC", "created_at": "2026-12-08T10:20:02Z", "content": "Command exited with code 0."}),
                        json.dumps({"step_index": 5, "type": "ERROR_MESSAGE", "created_at": "2026-12-08T10:20:03Z", "error": "User cancelled"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": "", "ANTIGRAVITY_APP_DATA_DIR": str(app_root)}):
                sources = trajectory.get_brain_sources()
                self.assertEqual(sources[0][1], brain)

            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                traj = trajectory.build_trajectory(cid, check_file_exists=False)
                json.dumps(traj, allow_nan=False)
                self.assertEqual(traj["rows"][1]["duration_s"], 600.0)
                self.assertIsNone(traj["rows"][3]["tokens"]["tok_per_s"])
                self.assertIsNone(traj["pending_action"])
                sub_row = next(r for r in traj["rows"] if r["kind"] == "subtool")
                self.assertEqual(sub_row["child_errors"], 1)

                det_inf = trajectory.get_step_detail(cid, 1, check_file_exists=False)
                json.dumps(det_inf, allow_nan=False)
                self.assertIsNone(det_inf["raw_entry"]["duration_s"])

                nested_srch = trajectory.search_trajectory(cid, "deep error", include_subagents=True)
                self.assertEqual(nested_srch["total_matches"], 1)
                self.assertEqual(nested_srch["matches"][0]["ancestor_row_ids"], [f"{cid}:2", f"{lvl1}:2"])
                self.assertEqual(nested_srch["matches"][0]["ancestor_subagent_ids"], [lvl1, lvl2])

                tp_stale = brain / "63636363-6363-6363-6363-636363636363" / ".system_generated" / "logs" / "transcript.jsonl"
                _write_jsonl(
                    tp_stale,
                    [
                        {"step_index": 0, "type": "USER_INPUT", "content": "Old"},
                        {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": '"ls"'}}]},
                    ],
                )
                os.utime(tp_stale, (1_700_000_000.0, 1_700_000_000.0))
                traj_stale = trajectory.build_trajectory("63636363-6363-6363-6363-636363636363", check_file_exists=False)
                self.assertIsNone(traj_stale["pending_action"])

    def test_context_window_overrides_checkpoint_tokens_and_cache_freshness(self) -> None:
        clean_env = {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": ""}
        with mock.patch.dict(os.environ, clean_env):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-neon-xhigh"), (512_000, "default"))
            self.assertEqual(trajectory._resolve_context_window("gemini-4-carbon-high"), (512_000, "default"))
            self.assertEqual(trajectory._resolve_context_window("claude-opus-4-6"), (200_000, "default"))
            self.assertEqual(trajectory._resolve_context_window(""), (128_000, "default"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "800K"}):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-neon-high"), (800_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))
            self.assertEqual(trajectory._resolve_context_window("claude-sonnet"), (200_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "0.75M"}):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-carbon"), (750_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "700000"}):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-hydrogen"), (700_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "80%"}):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-neon-xhigh"), (409_600, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))
            self.assertEqual(trajectory._resolve_context_window("gemini-4-carbon"), (800_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))

        for bad in ("abc", "-500", "0%", "150%", "500", "999999999", "1e309", "9" * 40):
            with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": bad}):
                self.assertEqual(trajectory._resolve_context_window("gemini-4-neon"), (512_000, "default"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "1M", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "400K"}):
            self.assertEqual(trajectory._resolve_context_window("claude-sonnet"), (1_000_000, "TRAJECTORY_CONTEXT_LIMIT"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "bad", "AGY_CLI_AUTO_COMPACT_OVERRIDE": "600K"}):
            self.assertEqual(trajectory._resolve_context_window("gemini-4-neon"), (600_000, "AGY_CLI_AUTO_COMPACT_OVERRIDE"))

        cid = "70707070-7070-7070-7070-707070707070"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(
                tp,
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Long session</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "completed_at": "2026-12-08T10:00:11Z",
                        "model": "gemini-4-neon-xhigh",
                        "input_tokens": 40_000,
                        "cache_read_tokens": 600_000,
                        "output_tokens": 500,
                    },
                    {
                        "step_index": 2,
                        "type": "CHECKPOINT",
                        "created_at": "2026-12-08T10:05:00Z",
                        "input_tokens": 400_000,
                        "cache_read_tokens": 0,
                        "output_tokens": 4_000,
                        "content": "Compacted summary",
                    },
                ],
            )
            base_env = {"TRAJECTORY_BRAIN_DIR": str(brain), "TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": ""}
            with mock.patch.dict(os.environ, base_env):
                t1 = trajectory.build_trajectory(cid, check_file_exists=False)
                ts1 = t1["token_summary"]
                self.assertEqual(ts1["context_window_max"], 512_000)
                self.assertEqual(ts1["context_current_tokens"], 640_000)
                self.assertEqual(ts1["context_pct"], 125.0)
                self.assertTrue(ts1["context_compacted_pending"])
                self.assertEqual(ts1["input_tokens"], 440_000)
                self.assertEqual(ts1["cache_read_tokens"], 600_000)
                self.assertEqual(ts1["output_tokens"], 4_500)
                self.assertEqual(ts1["last_cache_hit_pct"], 93.8)
                self.assertEqual(t1["turns"][0]["input_tokens"], 440_000)
                self.assertEqual(t1["turns"][0]["output_tokens"], 4_500)

            with mock.patch.dict(os.environ, {**base_env, "AGY_CLI_AUTO_COMPACT_OVERRIDE": "1M"}):
                t2 = trajectory.build_trajectory(cid, check_file_exists=False)
                self.assertNotEqual(t1["etag"], t2["etag"])
                self.assertEqual(t2["token_summary"]["context_window_max"], 1_000_000)
                self.assertEqual(t2["token_summary"]["context_limit_source"], "AGY_CLI_AUTO_COMPACT_OVERRIDE")
                self.assertEqual(t2["token_summary"]["context_pct"], 64.0)

            _write_jsonl(
                tp,
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Long session</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "model": "gemini-4-neon-xhigh",
                        "input_tokens": 10_000,
                        "cache_read_tokens": 90_000,
                        "output_tokens": 100,
                    },
                    {"step_index": 2, "type": "CHECKPOINT", "created_at": "2026-12-12T10:00:00Z", "content": "Compacted"},
                    {
                        "step_index": 3,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-12T10:05:00Z",
                        "model": "gemini-4-neon-xhigh",
                        "input_tokens": 30_000,
                        "cache_read_tokens": -50,
                        "output_tokens": 200,
                    },
                ],
            )
            with mock.patch.dict(os.environ, base_env):
                t3 = trajectory.build_trajectory(cid, check_file_exists=False)
                ts3 = t3["token_summary"]
                self.assertFalse(ts3["context_compacted_pending"])
                self.assertEqual(ts3["last_cache_read_tokens"], 0)
                self.assertEqual(ts3["last_input_tokens"], 30_000)
                self.assertEqual(ts3["last_cache_hit_pct"], 0.0)
                self.assertGreater(ts3["cache_hit_pct"], 60.0)
                self.assertEqual(ts3["context_current_tokens"], 30_000)

    def test_audit_edge_cases_huge_ints_naive_dates_model_boundaries_and_orphan_dirs(self) -> None:
        self.assertEqual(trajectory._safe_int(float("inf"), 7), 7)
        ts_1960 = trajectory.parse_ts("1960-01-01")
        self.assertIsNotNone(ts_1960)
        assert ts_1960 is not None
        self.assertLess(ts_1960, 0.0)
        self.assertIsNotNone(trajectory.parse_ts("0001-01-01T00:00:00"))

        with mock.patch.dict(os.environ, {"TRAJECTORY_CONTEXT_LIMIT": "", "AGY_CLI_AUTO_COMPACT_OVERRIDE": ""}):
            self.assertEqual(trajectory._estimate_context_window("o1"), 200_000)
            self.assertEqual(trajectory._estimate_context_window("o3-mini"), 200_000)
            self.assertEqual(trajectory._estimate_context_window("openai/o4-mini"), 200_000)
            self.assertEqual(trajectory._estimate_context_window("proto1"), 128_000)
            self.assertEqual(trajectory._estimate_context_window("studio4"), 128_000)
            self.assertEqual(trajectory._estimate_context_window("nemo12b"), 128_000)
            self.assertEqual(trajectory._estimate_context_window("v03"), 128_000)

        cid = "71717171-7171-7171-7171-717171717171"
        huge_digits = "9" * 4500
        with tempfile.TemporaryDirectory() as tmp:
            app_brain = Path(tmp) / "antigravity" / "brain"
            cli_brain = Path(tmp) / "antigravity-cli" / "brain"
            (app_brain / cid).mkdir(parents=True)
            cli_tp = cli_brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
            cli_tp.parent.mkdir(parents=True)
            cli_tp.write_text(
                "\n".join(
                    [
                        f'{{"step_index":0,"type":"USER_INPUT","huge":{huge_digits}}}',
                        json.dumps(
                            {
                                "step_index": 1,
                                "type": "PLANNER_RESPONSE",
                                "created_at": "1960-01-01",
                                "model": "custom/sk-proj-abcdefghijklmnopqrstuvwx",
                                "input_tokens": "not_an_int_secret",
                                "output_tokens": 10,
                                "tool_calls": [{"name": "read_file", "args": {"Path": f"[{huge_digits}]"}}],
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            env_val = f"{app_brain}{os.pathsep}{cli_brain}"
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": env_val}):
                src, _, _ = trajectory.locate_conversation(cid)
                self.assertEqual(src, "cli")
                traj = trajectory.build_trajectory(cid, check_file_exists=False, mask_secrets=True)
                self.assertNotIn("sk-proj-", traj["model"])
                self.assertEqual(len(traj["rows"]), 1)
                det = trajectory.get_step_detail(cid, 1, check_file_exists=False, mask_secrets=True)
                self.assertNotIn("sk-proj-", det["model"])
                self.assertGreaterEqual(det["redacted_count"], 1)
                self.assertIsNone(det["input_tokens"])
                self.assertEqual(det["output_tokens"], 10)
                listing = trajectory.list_sessions(limit=5, mask_secrets=True)
                self.assertNotIn("sk-proj-", listing["sessions"][0]["model"])

            ann_root = Path(tmp) / "antigravity"
            ann_dir = ann_root / "annotations"
            ann_dir.mkdir(parents=True, exist_ok=True)
            (ann_dir / f"{cid}.pbtxt").write_text('title: "' + ("x" * 1_100_000) + '"\n', encoding="utf-8")
            self.assertIsNone(trajectory.read_annotation_title(cid, root_dir=ann_root))

            cli_ann_dir = Path(tmp) / "antigravity-cli" / "annotations"
            cli_ann_dir.mkdir(parents=True, exist_ok=True)
            (cli_ann_dir / f"{cid}.pbtxt").write_text('subtitle: "No title key here"\n', encoding="utf-8")

            with (
                mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": "", "ANTIGRAVITY_APP_DATA_DIR": str(Path(tmp) / "antigravity-cli")}),
                mock.patch.object(trajectory, "fetch_service_titles", side_effect=[{cid: "Title A"}, {cid: "Title B"}]),
            ):
                e_a, _, _ = trajectory.compute_trajectory_etag(cid)
                e_b, _, _ = trajectory.compute_trajectory_etag(cid)
                self.assertNotEqual(e_a, e_b)


if __name__ == "__main__":
    unittest.main()
