from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import exporter, server, trajectory


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")


class TestSearchAndExport(unittest.TestCase):
    def setUp(self) -> None:
        trajectory.clear_caches()
        exporter.clear_export_rate_limit()

    def test_full_text_search_scans_full_transcript_and_subagents(self) -> None:
        parent = "55555555-5555-5555-5555-555555555555"
        child = "66666666-6666-6666-6666-666666666666"
        deep_padding = "x" * 500
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_jsonl(
                brain / parent / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Investigate</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "thinking": "short",
                        "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"DeepScout"', "TypeName": '"research"'}}],
                    },
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{child}"}}'},
                ],
            )
            _write_jsonl(
                brain / parent / ".system_generated" / "logs" / "transcript_full.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Investigate</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "thinking": f"{deep_padding} NEEDLE_IN_THINKING",
                        "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"DeepScout"', "TypeName": '"research"'}}],
                    },
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{child}"}}'},
                ],
            )
            _write_jsonl(
                brain / child / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "sub"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Found NEEDLE_IN_SUBAGENT here"},
                ],
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                res1 = trajectory.search_trajectory(parent, "NEEDLE_IN_THINKING")
                self.assertEqual(res1["total_matches"], 1)
                self.assertEqual(res1["matches"][0]["field"], "thinking")
                self.assertEqual(res1["matches"][0]["row_id"], f"{parent}:1")

                res2 = trajectory.search_trajectory(parent, "NEEDLE_IN_SUBAGENT")
                self.assertEqual(res2["total_matches"], 1)
                self.assertEqual(res2["matches"][0]["conversation_id"], child)
                self.assertEqual(res2["matches"][0]["parent_row_id"], f"{parent}:2")
                self.assertEqual(res2["matches"][0]["ancestor_subagent_ids"], [child])

                res_and = trajectory.search_trajectory(parent, "Found here")
                self.assertEqual(res_and["total_matches"], 1)
                self.assertEqual(res_and["matches"][0]["conversation_id"], child)

                res_phrase = trajectory.search_trajectory(parent, '"Found here"')
                self.assertEqual(res_phrase["total_matches"], 0)

                self.assertEqual(exporter._fmt_dur(0.25), "250ms")
                self.assertEqual(exporter._fmt_dur(59.96), "1m00s")
                self.assertEqual(exporter._fmt_dur(119.6), "2m00s")
                self.assertEqual(exporter._fmt_dur(3599.6), "1h00m")
                self.assertEqual(exporter._fmt_dur(57600.0), "16h00m")

    def test_markdown_exports_redact_and_write_exclusively(self) -> None:
        cid = "77777777-7777-7777-7777-777777777777"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            out_dir = Path(tmp) / "downloads"
            out_dir.mkdir()
            _write_jsonl(
                brain / cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Deploy</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "model": "gemini-4-neon",
                        "input_tokens": 500,
                        "cache_read_tokens": 500,
                        "output_tokens": 80,
                        "tool_calls": [
                            {"name": "edit_file", "args": {"Path": '"/tmp/app.py"', "Target": '"a=1"', "Replacement": '"a=2"'}},
                            {"name": "run_command", "args": {"CommandLine": '"echo $TOKEN"'}},
                        ],
                    },
                    {"step_index": 2, "type": "GENERIC", "created_at": "2026-12-08T10:00:02Z", "content": "Created At: 2026-12-08T10:00:02Z\nCompleted At: 2026-12-08T10:00:03Z\nEdited app.py"},
                    {
                        "step_index": 3,
                        "type": "GENERIC",
                        "created_at": "2026-12-08T10:00:03Z",
                        "content": "Created At: 2026-12-08T10:00:03Z\nCompleted At: 2026-12-08T10:00:04Z\nCommand exited with code 0.\n\nCommand output:\nOPENAI_API_KEY=sk-proj-1234567890abcdefghij1234567890",
                    },
                ],
            )
            with (
                mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}, clear=False),
                mock.patch.object(exporter, "_safe_export_dir", return_value=out_dir),
            ):
                os.environ.pop("TRAJECTORY_ALLOW_DISK_EXPORT", None)
                md_full = exporter.export_trajectory(cid, export_format="markdown", mode="full", redact=True, lang="en", save_to_disk=False)
                self.assertIn("# Trajectory", md_full["content"])
                self.assertIn("Model: `gemini-4-neon`", md_full["content"])
                self.assertNotIn("Model : ", md_full["content"])
                self.assertIn("```diff", md_full["content"])
                self.assertIn("(2 tool call(s))", md_full["content"])
                self.assertIn("[REDACTED]", md_full["content"])
                self.assertNotIn("sk-proj-1234567890", md_full["content"])
                self.assertEqual(md_full["redacted_count"], 1)

                md_step3 = exporter.export_trajectory(cid, export_format="markdown", mode="full", redact=True, step_indices=[3], save_to_disk=False)
                self.assertEqual(md_step3["redacted_count"], 1)
                self.assertIn("## Turn 1", md_step3["content"])
                self.assertIn("Turns: 1 | Steps: 1 | Errors: 0", md_step3["content"])
                self.assertNotIn("Edited app.py", md_step3["content"])

                det_step3 = trajectory.get_step_detail(cid, 3, check_file_exists=False, mask_secrets=True)
                self.assertEqual(det_step3["redacted_count"], 1)
                self.assertEqual(det_step3["command_info"]["output"], "OPENAI_API_KEY=[REDACTED]")

                md_empty = exporter.export_trajectory(cid, export_format="markdown", mode="full", step_indices=[], save_to_disk=False)
                self.assertNotIn("Edited app.py", md_empty["content"])
                self.assertNotIn("Deploy", md_empty["content"].split("\n", 2)[2])
                self.assertEqual(md_empty["redacted_count"], 0)

                with self.assertRaises(ValueError):
                    exporter.export_trajectory(cid, export_format="chrome_trace", save_to_disk=False)

                saved1 = exporter.export_trajectory(cid, export_format="markdown", mode="summary", save_to_disk=True)
                saved2 = exporter.export_trajectory(cid, export_format="markdown", mode="summary", save_to_disk=True)
                self.assertTrue(saved1["saved"])
                self.assertTrue(saved2["saved"])
                self.assertNotEqual(saved1["path"], saved2["path"])
                self.assertTrue(Path(saved1["path"]).is_file())
                self.assertTrue(Path(saved2["path"]).is_file())

    def test_markdown_full_uses_dynamic_fences_linear_pairing_and_rate_limit(self) -> None:
        cid = "88888888-8888-8888-8888-888888888888"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            out_dir = Path(tmp) / "downloads"
            out_dir.mkdir()
            entries = [
                {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Fence test</USER_REQUEST>"},
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-08T10:00:01Z",
                    "tool_calls": [
                        {"name": "run_command", "args": {"CommandLine": '"cat README.md"'}},
                        {"name": "run_command", "args": {"CommandLine": '"echo hi"'}},
                    ],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-08T10:00:01Z\nCompleted At: 2026-12-08T10:00:02Z\nCommand exited with code 0.\n\nCommand output:\n```python\nprint(1)\n```",
                },
                {
                    "step_index": 3,
                    "type": "GENERIC",
                    "content": "Created At: 2026-12-08T10:00:02Z\nCompleted At: 2026-12-08T10:00:03Z\nCommand exited with code 0.\n\nCommand output:\nhi",
                },
            ]
            _write_jsonl(brain / cid / ".system_generated" / "logs" / "transcript.jsonl", entries)
            with (
                mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}, clear=False),
                mock.patch.object(exporter, "_safe_export_dir", return_value=out_dir),
            ):
                os.environ.pop("TRAJECTORY_ALLOW_DISK_EXPORT", None)
                trajectory.build_trajectory(cid, check_file_exists=False)
                with mock.patch.object(exporter, "_pair_planner_tools", wraps=trajectory._pair_planner_tools) as spy:
                    md = exporter.export_trajectory(cid, export_format="markdown", mode="full", save_to_disk=False)
                    self.assertEqual(spy.call_count, 1)
                    self.assertIn("````text", md["content"])

                with mock.patch.dict(os.environ, {"TRAJECTORY_ALLOW_DISK_EXPORT": "0"}, clear=False):
                    with mock.patch.object(exporter, "_build_markdown") as spy_md:
                        with self.assertRaises(ValueError):
                            exporter.export_trajectory(cid, export_format="markdown", mode="full", save_to_disk=True)
                        spy_md.assert_not_called()

                for _ in range(10):
                    exporter.export_trajectory(cid, export_format="markdown", mode="summary", save_to_disk=True)
                with self.assertRaises(ValueError):
                    exporter.export_trajectory(cid, export_format="markdown", mode="summary", save_to_disk=True)

    def test_export_redacts_slug_neutralizes_details_and_truncates_huge_markdown(self) -> None:
        cid = "89898989-8989-8989-8989-898989898989"
        secret_tok = "sk-proj-1234567890abcdefghij1234567890"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_jsonl(
                brain / cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "created_at": "2026-12-08T10:00:00Z",
                        "content": f"<USER_REQUEST>Fix key {secret_tok}</USER_REQUEST>",
                    },
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "content": "Line one\nLine two\nLine three\n<script>alert(1)</script>\n```unclosed",
                        "thinking": "Beware of </details> closing early!",
                    },
                ],
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                md = exporter.export_trajectory(cid, export_format="markdown", mode="full", redact=True, save_to_disk=False)
                self.assertNotIn("sk-proj", md["filename"])
                self.assertNotIn("1234567890", md["filename"])
                self.assertIn("  Line one\n  Line two\n  Line three", md["content"])
                self.assertIn("````markdown", md["content"])
                self.assertIn("&lt;/details>", md["content"])
                self.assertEqual(md["redacted_count"], 1)

                with mock.patch.object(exporter, "MAX_EXPORT_BYTES", 260):
                    md_trunc = exporter.export_trajectory(cid, export_format="markdown", mode="full", redact=True, save_to_disk=False)
                    self.assertTrue(md_trunc["truncated"])
                    self.assertLessEqual(md_trunc["size_bytes"], 260)

    def test_export_redacts_quoted_secret_past_preview_truncation_boundary(self) -> None:
        cid = "90909090-9090-9090-9090-909090909090"
        pad = "p" * 245
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_jsonl(
                brain / cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-08T10:00:00Z", "content": "<USER_REQUEST>Check</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-08T10:00:01Z",
                        "content": f'{pad} PASSWORD="secret with spaces past preview cap"',
                    },
                ],
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                md_sum = exporter.export_trajectory(cid, export_format="markdown", mode="summary", redact=True, save_to_disk=False)
                self.assertIn("# Trajectory", md_sum["content"])
                self.assertNotIn("secret with spaces", md_sum["content"])
                self.assertGreaterEqual(md_sum["redacted_count"], 1)

                md_fr = exporter.export_trajectory(cid, export_format="markdown", mode="summary", redact=True, lang="fr-FR", save_to_disk=False)
                self.assertIn("# Trajectoire", md_fr["content"])
                self.assertIn("Modèle : ", md_fr["content"])
                md_de = exporter.export_trajectory(cid, export_format="markdown", mode="summary", redact=True, lang="de-DE", save_to_disk=False)
                self.assertIn("# Trajectory", md_de["content"])
                self.assertIn("Model: ", md_de["content"])

    def test_safe_export_dir_resolves_antigravity_xdg_and_override(self) -> None:
        import time

        t0 = time.perf_counter()
        self.assertIsNone(exporter._XDG_DOWNLOAD_RE.match('XDG_DOWNLOAD_DIR="' + ("\\\\" * 60) + "x"))
        self.assertLess(time.perf_counter() - t0, 0.05)

        for unc in (r"\\evil\share\dl", "//evil/share/dl", r"\\?\C:\tmp"):
            self.assertIsNone(exporter._validate_export_dir(unc, expand_env=True))
            self.assertIsNone(exporter._validate_export_dir(unc, expand_env=False))

        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_cfg = fake_home / ".config"
            xdg_first = fake_home / "FirstDL"
            xdg_dl = fake_home / "Téléchargements"
            agy_dl = fake_home / "agy-downloads"
            pref_dl = fake_home / "pref-downloads"
            env_dl = fake_home / "env-downloads"
            literal_dl = fake_home / "$HOME_literal"
            outside_part = Path(tmp) / "outside_part"
            outside_dl = Path(tmp) / "outside_dl"
            for d in (fake_cfg, xdg_first, xdg_dl, agy_dl, pref_dl, env_dl, literal_dl, outside_part, outside_dl):
                d.mkdir(parents=True, exist_ok=True)
            (fake_cfg / "user-dirs.dirs").write_text(
                'XDG_DOWNLOAD_DIR="$HOME/FirstDL"\nXDG_DOWNLOAD_DIR="$HOME/Téléchargements" # active\n',
                encoding="utf-8",
            )

            with (
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(exporter.sys, "platform", "linux"),
                mock.patch.dict(
                    os.environ,
                    {"XDG_CONFIG_HOME": str(fake_cfg), "TRAJECTORY_EXPORT_DIR": "", "HOME_EXPORTS": str(env_dl)},
                    clear=False,
                ),
            ):
                self.assertEqual(exporter._safe_export_dir(), xdg_dl.resolve())
                self.assertEqual(exporter._validate_export_dir("$HOME_EXPORTS", expand_env=True), env_dl.resolve())
                self.assertEqual(exporter._validate_export_dir(str(literal_dl), expand_env=False), literal_dl.resolve())

                with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/cfg"}, clear=False):
                    self.assertEqual(exporter._safe_export_dir(), xdg_dl.resolve())

                evil_part = fake_cfg / "Antigravity" / "Partitions" / "evil-part"
                evil_part.parent.mkdir(parents=True, exist_ok=True)
                (outside_part / "Preferences").write_text(
                    json.dumps({"download": {"default_directory": str(outside_dl)}}), encoding="utf-8"
                )
                try:
                    evil_part.symlink_to(outside_part, target_is_directory=True)
                    self.assertEqual(exporter._safe_export_dir(), xdg_dl.resolve())
                except OSError:
                    pass

                pref_file = fake_cfg / "Antigravity" / "Partitions" / "hub-browser-anonymous" / "Preferences"
                pref_file.parent.mkdir(parents=True, exist_ok=True)
                pref_file.write_text(json.dumps({"download": {"default_directory": str(pref_dl)}}), encoding="utf-8")
                self.assertEqual(exporter._safe_export_dir(), pref_dl.resolve())

                agy_cfg = fake_home / ".gemini" / "config" / "config.json"
                agy_cfg.parent.mkdir(parents=True, exist_ok=True)
                agy_cfg.write_text(json.dumps({"userSettings": {"browserDownloadLocation": str(agy_dl)}}), encoding="utf-8")
                self.assertEqual(exporter._safe_export_dir(), agy_dl.resolve())

                with mock.patch.dict(os.environ, {"TRAJECTORY_EXPORT_DIR": str(env_dl)}, clear=False):
                    self.assertEqual(exporter._safe_export_dir(), env_dl.resolve())

                with mock.patch.dict(os.environ, {"TRAJECTORY_EXPORT_DIR": str(fake_home / "nonexistent")}, clear=False):
                    with self.assertRaises(ValueError):
                        exporter._safe_export_dir()

            with (
                mock.patch.object(Path, "home", return_value=Path("/")),
                mock.patch.object(exporter.sys, "platform", "linux"),
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(Path(tmp) / "no_cfg"), "TRAJECTORY_EXPORT_DIR": ""}, clear=False),
            ):
                with self.assertRaises(ValueError):
                    exporter._safe_export_dir()

    def test_markdown_singular_child_error_and_redacted_header_note(self) -> None:
        root_cid = "73737373-7373-7373-7373-737373737373"
        sub_cid = "74747474-7474-7474-7474-747474747474"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            _write_jsonl(
                brain / sub_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "Sub"},
                    {"step_index": 1, "type": "ERROR_MESSAGE", "error": "boom"},
                ],
            )
            _write_jsonl(
                brain / root_cid / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Check</USER_REQUEST>"},
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "model": "custom/sk-proj-abcdefghijklmnopqrstuvwx",
                        "tool_calls": [{"name": "invoke_subagent", "args": {"Role": '"Scout"'}}],
                    },
                    {"step_index": 2, "type": "GENERIC", "content": f'{{"conversationId": "{sub_cid}"}}'},
                ],
            )
            ann_dir = Path(tmp) / "annotations"
            ann_dir.mkdir(parents=True, exist_ok=True)
            (ann_dir / f"{root_cid}.pbtxt").write_text('title: "Line1\\nLine2"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                exp = exporter.export_trajectory(root_cid, mode="summary", redact=True, lang="fr", save_to_disk=False)
                self.assertIn("1 erreur", exp["content"])
                self.assertNotIn("1 erreurs", exp["content"])
                self.assertNotIn("sk-proj-", exp["content"])
                lines = exp["content"].splitlines()
                self.assertEqual(lines[0], "# Trajectoire — Line1 Line2")
                self.assertIn("secret(s) masqué(s)", lines[1])


if __name__ == "__main__":
    unittest.main()
