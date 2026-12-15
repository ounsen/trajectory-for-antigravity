from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src import server, ui_builder

ROOT = Path(__file__).resolve().parent.parent


def _find_js_runtime() -> str | None:
    if shutil.which("node"):
        return "node"
    if shutil.which("deno"):
        return "deno"
    if shutil.which("bun"):
        return "bun"
    return None


class TestFrontendIntegrity(unittest.TestCase):
    def test_all_js_element_ids_exist_in_template(self) -> None:
        template = (ROOT / "ui" / "template.html").read_text(encoding="utf-8")
        app_js = ui_builder.load_app_script()
        template_ids = set(re.findall(r'\bid="([^"]+)"', template))
        used_ids = set(re.findall(r'\bel\("([^"]+)"\)', app_js))
        missing = sorted(used_ids - template_ids)
        self.assertEqual(missing, [], msg=f"Missing element IDs in template.html: {missing}")

    def test_i18n_fr_en_key_parity_and_usage(self) -> None:
        app_js = ui_builder.load_app_script()
        m_fr = re.search(r"fr:\s*\{(.*?)\n  \},\n  en:", app_js, re.DOTALL)
        m_en = re.search(r"en:\s*\{(.*?)\n  \},\n\};", app_js, re.DOTALL)
        self.assertIsNotNone(m_fr)
        self.assertIsNotNone(m_en)
        assert m_fr and m_en
        fr_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+):", m_fr.group(1), re.MULTILINE))
        en_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+):", m_en.group(1), re.MULTILINE))
        self.assertEqual(fr_keys, en_keys)
        used_keys = set(re.findall(r'\bt\("([^"]+)"', app_js))
        self.assertEqual(sorted(used_keys - fr_keys), [])

    def test_mcp_tool_visibility_isolation(self) -> None:
        resp = server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert resp is not None
        tools = resp["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertIn("open_trajectory", names)
        self.assertNotIn("app_export_markdown", names)
        for tool in tools:
            meta = tool.get("_meta") or {}
            ui_meta = meta.get("ui") or {}
            if tool["name"] == "open_trajectory":
                self.assertEqual(ui_meta.get("resourceUri"), server.APP_URI)
            else:
                self.assertEqual(ui_meta.get("visibility"), ["app"], msg=f"{tool['name']} must be app-only")

    def test_plugin_manifest_mcp_prefix_and_third_party_licenses(self) -> None:
        plugin_raw = (ROOT / "plugin.json").read_text(encoding="utf-8")
        self.assertNotIn("perfetto", plugin_raw.lower())
        plugin_meta = json.loads(plugin_raw)
        mcp_cfg = json.loads((ROOT / "mcp_config.json").read_text(encoding="utf-8"))
        plugin_name = plugin_meta["name"]
        for srv_name in mcp_cfg["mcpServers"]:
            prefix = f"mcp_{plugin_name}_{srv_name}_"
            for tool in server.TOOL_DEFINITIONS:
                self.assertLessEqual(
                    len(prefix) + len(tool["name"]),
                    64,
                    msg=f"Tool name {prefix}{tool['name']} exceeds 64 chars",
                )
            self.assertLessEqual(len(prefix), 28, msg=f"MCP prefix {prefix!r} is too long")

        notices = (ROOT / "vendor" / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
        self.assertIn("@modelcontextprotocol/ext-apps", notices)
        self.assertIn("zod", notices)
        self.assertIn("Colin McDonnell", notices)
        license_txt = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("THIRD_PARTY_LICENSES.txt", license_txt)

    def test_built_html_integrity(self) -> None:
        html = ui_builder.build_app_html()
        m_csp = re.search(r"script-src 'nonce-([^']+)'", html)
        self.assertIsNotNone(m_csp)
        assert m_csp is not None
        nonce = m_csp.group(1)
        self.assertIn(f'<style nonce="{nonce}">', html)
        self.assertIn(f'<script type="module" nonce="{nonce}">', html)
        self.assertIn('popover="manual"', html)
        self.assertIn("getInspectorCopyText", html)
        self.assertIn("data-copy-inline", html)
        self.assertIn("state.trajectory?.conversation_id", html)
        self.assertIn("refreshTrajectory(state.selectedSessionId, true)", html)
        self.assertIn("pendingForce", html)
        self.assertIn("mask_secrets: reqMask", html)
        self.assertIn("btn-nav-back", html)
        self.assertIn("query-suggest", html)
        self.assertIn("split-resizer", html)
        self.assertIn("data-raw-json-filter", html)
        self.assertIn("data-add-filter", html)
        self.assertIn("prefers-reduced-motion", html)
        self.assertIn("suggestIdx: -1", html)
        self.assertIn("restoreRawFilter", html)
        self.assertIn("preserveRawFilterFocus", html)
        self.assertIn("initConnection", html)
        self.assertIn("UUID_RE", html)
        self.assertIn("exportEmpty", html)
        self.assertIn("exportCancelled", html)
        self.assertNotIn("navigator.language", html)
        self.assertIn('replace(/\\u0000/g, "")', html)
        mcp_cfg = (ROOT / "mcp_config.json").read_text(encoding="utf-8")
        self.assertIn('"-B"', mcp_cfg)
        self.assertIn('"--python"', mcp_cfg)
        self.assertIn('">=3.12"', mcp_cfg)
        license_txt = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_txt)
        self.assertNotIn("fmtCost", html)
        self.assertNotIn("estimated_cost_usd", html)
        self.assertIn("const __EXT_APPS=", html)
        self.assertIn("app_export_trajectory", html)
        self.assertIn("exp-md-copy", html)
        self.assertNotIn("exp-trace", html)
        self.assertNotIn("Perfetto", html)
        self.assertIn("app_search_trajectory", html)
        self.assertIn("timeline-zoom", html)
        self.assertIn("btn-zoom-in", html)
        self.assertIn("setTimelineZoom", html)
        self.assertIn("renderVirtualSlice", html)
        self.assertIn("VIRT_THRESHOLD", html)
        self.assertIn("classifyCacheFreshness", html)
        self.assertIn("updateCacheFreshnessUi", html)
        self.assertIn("context_limit_source", html)
        self.assertFalse((ROOT / "ui" / "app.js").exists(), "Legacy monolithic ui/app.js should not exist")
        self.assertGreater(len(html), 500_000)

    @unittest.skipUnless(_find_js_runtime() is not None, "no JS runtime (node/deno/bun) installed")
    def test_js_syntax_and_pure_helpers_behavior(self) -> None:
        rt_name = _find_js_runtime()
        assert rt_name is not None
        app_js = ui_builder.load_app_script()

        for mod_name in ui_builder.JS_MODULES:
            mod_path = ROOT / "ui" / "js" / mod_name
            mod_src = mod_path.read_text(encoding="utf-8")
            if rt_name == "node":
                syn = subprocess.run(["node", "--check", str(mod_path)], capture_output=True, text=True, timeout=10)
            elif rt_name == "deno":
                syn = subprocess.run(
                    ["deno", "eval", "const s = await new Response(Deno.stdin.readable).text(); new Function(s);"],
                    input=mod_src,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                )
            else:
                syn = subprocess.run(
                    ["bun", "-e", "const s = await Bun.stdin.text(); new Function(s);"],
                    input=mod_src,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                )
            self.assertEqual(syn.returncode, 0, msg=f"{mod_name}: {syn.stderr or syn.stdout}")

        if rt_name == "node":
            vendor_js = (ROOT / "vendor" / "ext-apps.bundle.js").read_text(encoding="utf-8")
            combined_module = f"{vendor_js}\n{app_js}"
            syn_all = subprocess.run(
                ["node", "--input-type=module", "--check"],
                input=combined_module,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            self.assertEqual(syn_all.returncode, 0, msg=syn_all.stderr or syn_all.stdout)

        def _extract_fn(name: str) -> str:
            m = re.search(rf"function {name}\([^)]*\)\s*\{{", app_js)
            self.assertIsNotNone(m, msg=f"Missing {name}")
            assert m is not None
            start = m.start()
            depth = 0
            i = m.end() - 1
            n = len(app_js)
            quote = ""
            prev_sig = "{"
            while i < n:
                ch = app_js[i]
                if quote:
                    if ch == "\\" and i + 1 < n:
                        i += 2
                        continue
                    if ch == quote:
                        quote = ""
                        prev_sig = "s"
                    i += 1
                    continue
                if ch == "/" and prev_sig in "(,=:[!&|?{};\n":
                    i += 1
                    in_cls = False
                    while i < n:
                        rc = app_js[i]
                        if rc == "\\" and i + 1 < n:
                            i += 2
                            continue
                        if rc == "[":
                            in_cls = True
                        elif rc == "]":
                            in_cls = False
                        elif rc == "/" and not in_cls:
                            i += 1
                            break
                        i += 1
                    prev_sig = "r"
                    continue
                if ch in ('"', "'", "`"):
                    quote = ch
                    i += 1
                    continue
                if ch == "{":
                    depth += 1
                    prev_sig = "{"
                elif ch == "}":
                    depth -= 1
                    prev_sig = "}"
                    if depth == 0:
                        return app_js[start : i + 1]
                elif not ch.isspace():
                    prev_sig = ch
                i += 1
            raise AssertionError(f"Unclosed {name}")

        harness = "\n".join(
            [
                "const state = { lang: 'en', assistantTab: 'thinking', inspectorMode: 'overview', realtimeBounds: null };",
                "const QUERY_FIELDS = new Set(['kind', 'type', 'tool', 'status', 'turn', 'step', 'ms', 'exit', 'code', 'args', 'result', 'error', 'text']);",
                "const I18N_MIN = { en: { badgeTool: 'TOOL', badgeUser: 'USER', badgeAssistant: 'ASSISTANT', badgeSubtool: 'SUB-TOOL', badgeError: 'ERROR', badgeContext: 'CONTEXT', badgeCompacted: 'COMPACTED' } };",
                "const t = (k) => I18N_MIN.en[k] || k;",
                "const assertEq = (a, b) => { if (a !== b) throw new Error(`Expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); };",
                "const assertOk = (v, m) => { if (!v) throw new Error(m || 'Assertion failed'); };",
                _extract_fn("esc"),
                _extract_fn("localizedBadge"),
                _extract_fn("resolveLocaleLang"),
                _extract_fn("fmtDur"),
                _extract_fn("fmtAxisTick"),
                _extract_fn("fmtRelativeAge"),
                _extract_fn("classifyCacheFreshness"),
                _extract_fn("highlight"),
                _extract_fn("fmtClockTime"),
                _extract_fn("isSafeLocalFileUri"),
                _extract_fn("renderInlineMd"),
                _extract_fn("renderSafeMarkdown"),
                _extract_fn("tokenizeQueryString"),
                _extract_fn("unquoteQueryValue"),
                _extract_fn("parseRangeSpec"),
                _extract_fn("parseMsSpec"),
                _extract_fn("wildcardToRegex"),
                _extract_fn("parseQueryToken"),
                _extract_fn("parseQueryTokens"),
                _extract_fn("extractFreeTextTerms"),
                _extract_fn("extractFreeTextQuery"),
                _extract_fn("evaluateQueryToken"),
                _extract_fn("rowMatchesQuery"),
                _extract_fn("formatJsonHighlighted"),
                _extract_fn("resolveAssistantTab"),
                _extract_fn("getInspectorCopyText"),
                _extract_fn("computeRealtimeLayout"),
                "assertEq(highlight('a & b < c', 'amp'), 'a &amp; b &lt; c');",
                "assertEq(highlight('a & b', '&'), 'a <mark class=\"hl\">&amp;</mark> b');",
                "assertEq(highlight('alpha middle beta', ['alpha', 'beta']), '<mark class=\"hl\">alpha</mark> middle <mark class=\"hl\">beta</mark>');",
                "assertEq(fmtDur(0.25), '250ms');",
                "assertEq(fmtDur(59.96), '1m00s');",
                "assertEq(fmtDur(119.6), '2m00s');",
                "assertEq(fmtDur(3599.6), '1h00m');",
                "assertEq(fmtDur(57600), '16h00m');",
                "assertEq(fmtAxisTick(0, 10), '0s');",
                "assertEq(fmtAxisTick(259210, 10), '+72h00m10s');",
                "assertEq(fmtAxisTick(60.2, 0.2), '+1m00.2s');",
                "assertEq(fmtAxisTick(119.99999999999997, 0.2), '+2m00.0s');",
                "assertEq(fmtAxisTick(3599.9999999999995, 0.2), '+1h00m00.0s');",
                "assertEq(fmtAxisTick(259200, 3600), '+72h00m');",
                "assertEq(fmtRelativeAge(0), '0s');",
                "assertEq(fmtRelativeAge(-10), '0s');",
                "assertEq(fmtRelativeAge(59), '59s');",
                "assertEq(fmtRelativeAge(125), '2m');",
                "assertEq(fmtRelativeAge(7200), '2h');",
                "assertEq(fmtRelativeAge(172800, 'j'), '2j');",
                "assertEq(fmtRelativeAge(NaN), '');",
                "assertEq(classifyCacheFreshness(null, 1000000, false), null);",
                "assertEq(classifyCacheFreshness(1000, 1000000 - 5000, false).state, 'warm');",
                "assertEq(classifyCacheFreshness(1000, 1000000 + 179000, false).state, 'warm');",
                "assertEq(classifyCacheFreshness(1000, 1000000 + 180000, false).state, 'uncertain');",
                "assertEq(classifyCacheFreshness(1000, 1000000 + 1800000, false).state, 'cold');",
                "assertEq(classifyCacheFreshness(1000, 1000000 + 5000, true).state, 'compacted');",
                "assertEq(isSafeLocalFileUri('file:///C:/a.py'), true);",
                "assertEq(isSafeLocalFileUri('file://evil/share/a.py'), false);",
                "assertEq(isSafeLocalFileUri('file:///%5c%5cevil.com%5cshare%5ca.txt'), false);",
                "assertEq(isSafeLocalFileUri('file:///tmp/a\\\\b'), false);",
                "assertEq(isSafeLocalFileUri('file:///C:/a.txt?query=1'), false);",
                "assertEq(isSafeLocalFileUri('file:///C:/a.txt#frag'), false);",
                "assertEq(isSafeLocalFileUri('file:///tmp/%2e%2e/etc/passwd'), false);",
                "assertEq(isSafeLocalFileUri('file:///tmp/a%0ab.txt'), false);",
                "const md = renderInlineMd('see [Py](https://en.wikipedia.org/wiki/Python_(lang)) \\u00000\\u0000 `x`');",
                "assertOk(md.includes('https://en.wikipedia.org/wiki/Python_(lang)'), 'paren url');",
                "assertOk(!md.includes('<code>x</code> <code>x</code>'), 'nul injection');",
                "const mdCodeLink = renderInlineMd('See [`app.js`](https://example.com/app.js)');",
                "assertOk(mdCodeLink.includes('<code>app.js</code>'), 'inline code inside link');",
                "assertOk(!mdCodeLink.includes('\\u0000'), 'no raw nul token in link');",
                "const tMd0 = Date.now();",
                "renderInlineMd('[wiki](https://en.wikipedia.org/wiki/A_(b_(c)))');",
                "renderInlineMd('[link](' + 'a'.repeat(40) + ' ');",
                "assertOk(Date.now() - tMd0 < 200, 'renderInlineMd linear time');",
                "const md4 = renderSafeMarkdown('##### H5\\n###### H6\\n````md\\n```js\\nconst x = 1;\\n```\\n````\\nUse ```inline``` ok');",
                "assertOk(md4.includes('<h5>H5</h5>'), 'h5');",
                "assertOk(md4.includes('<h6>H6</h6>'), 'h6');",
                "assertOk(md4.includes('```js'), 'nested 3-backtick inside 4-backtick');",
                "assertOk(md4.includes('<p>Use'), 'inline backticks do not start fence');",
                "const cpThink = getInspectorCopyText({ kind: 'assistant' }, { content: 'ans', thinking: 'thoughts', tool_calls: [] });",
                "assertEq(cpThink, 'thoughts');",
                "const cpDiff = getInspectorCopyText({ kind: 'tool' }, { content: 'ok', diff_blocks: [{ lines: [{ kind: 'del', text: 'a' }, { kind: 'add', text: 'b' }] }] });",
                "assertEq(cpDiff, '-a\\n+b');",
                "state.inspectorMode = 'raw';",
                "const cpRaw = getInspectorCopyText({ kind: 'tool' }, { raw_entry: { step_index: 3, ok: true } });",
                "assertOk(cpRaw.includes('\"step_index\": 3'), 'raw copy');",
                "state.inspectorMode = 'overview';",
                "const rt = computeRealtimeLayout([{ row_id: '1', lane: 2, start_ts: 100, end_ts: 105 }, { row_id: '2', lane: 2, start_ts: 101, end_ts: 104 }]);",
                "assertEq(rt[0].subLane, 0); assertEq(rt[1].subLane, 1);",
                "const rtNull = computeRealtimeLayout([{ row_id: 'a', lane: 0, start_ts: null, end_ts: null, duration_s: 1 }, { row_id: 'b', lane: 2, start_ts: 1796858601, end_ts: 1796858610, duration_s: 9 }]);",
                "assertOk(state.realtimeBounds.minTs > 1700000000, 'no 1970 collapse');",
                "assertOk(rtNull[1].width > 0.5, 'non-collapsed width');",
                "const rtBadDur = computeRealtimeLayout([{ row_id: 'x', lane: 2, start_ts: 100, end_ts: null, duration_s: 'bad' }]);",
                "assertOk(Number.isFinite(rtBadDur[0].width) && rtBadDur[0].width > 0, 'non-numeric duration_s must stay finite');",
                "const toks = tokenizeQueryString('tool:edit_* -status:ok \"git push\" \"error: timeout\" http://example.com ms:abc');",
                "assertEq(toks.length, 6);",
                "const parsed = parseQueryTokens(toks);",
                "assertEq(parsed[0].field, 'tool');",
                "assertEq(parsed[1].negated, true);",
                "assertEq(parsed[2].field, 'text'); assertEq(parsed[2].value, 'git push'); assertEq(parsed[2].quoted, true);",
                "assertEq(parsed[3].field, 'text'); assertEq(parsed[3].value, 'error: timeout'); assertEq(parsed[3].quoted, true);",
                "assertEq(parsed[4].field, 'text'); assertEq(parsed[4].value, 'http://example.com');",
                "assertEq(parsed[5].invalid, true);",
                "assertEq(extractFreeTextQuery(parsed), '\"git push\" \"error: timeout\" http://example.com');",
                "assertEq(extractFreeTextTerms(parsed).join('|'), 'git push|error: timeout|http://example.com');",
                "const negQuoted = parseQueryToken('-\"error: timeout\"');",
                "assertEq(negQuoted.field, 'text'); assertEq(negQuoted.negated, true); assertEq(negQuoted.value, 'error: timeout');",
                "const rowEdit = { id: 'c:1', kind: 'tool', badge: 'TOOL', tool_name: 'edit_file', status: 'DONE', is_error: false, turn: 2, step_index: 5, duration_s: 1.5, exit_code: null, args_preview: 'truncated...', file_path: '/very/long/workspace/path/components/Button.tsx', result_preview: 'ok' };",
                "const rowFail = { id: 'c:2', kind: 'tool', badge: 'TOOL', tool_name: 'run_command', status: 'DONE', is_error: true, turn: 2, step_index: 6, duration_s: 0.4, exit_code: 1, args_preview: 'pytest', result_preview: 'timeout' };",
                "const srvMap = new Map([['c:1', { row_id: 'c:1', field: 'content' }]]);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(tokenizeQueryString('alpha -beta')), srvMap), true);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(tokenizeQueryString('alpha -ok')), srvMap), false);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(['args:Button.tsx']), new Map()), true);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(['tool']), new Map()), true);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(['tool:edit_*', 'turn:1-3', 'ms:>1000', 'ms:abc']), new Map()), true);",
                "assertEq(rowMatchesQuery(rowEdit, parseQueryTokens(['-tool:edit_*']), new Map()), false);",
                "assertEq(rowMatchesQuery(rowFail, parseQueryTokens(['status:error', 'exit:1', 'error:timeout']), new Map()), true);",
                "assertEq(rowMatchesQuery(rowFail, parseQueryTokens(['exit:0']), new Map()), false);",
                "const rowSub = { id: 'c:3', kind: 'subtool', badge: 'SUB-TOOL', tool_name: 'research', orchestration_tool: 'invoke_subagent', status: 'DONE', is_error: false, turn: 1, step_index: 7, args_preview: 'Scout', result_preview: '' };",
                "assertEq(rowMatchesQuery(rowSub, parseQueryTokens(['tool:invoke_subagent']), new Map()), true);",
                "assertEq(rowMatchesQuery(rowSub, parseQueryTokens(['tool:research']), new Map()), true);",
                "const jh = formatJsonHighlighted({ key: '<script>1</script>', n: 42, ok: true }, '42');",
                "assertEq(jh.matchCount, 1);",
                "assertOk(!jh.html.includes('<script>'), 'json xss safe');",
                "assertOk(jh.html.includes('json-n'), 'json number span');",
                "assertOk(/^\\d{2}:\\d{2}:\\d{2}$/.test(fmtClockTime('2026-12-09T10:20:30Z', null)), 'clock format');",
                "assertEq(resolveLocaleLang('fr'), 'fr');",
                "assertEq(resolveLocaleLang('fr-FR'), 'fr');",
                "assertEq(resolveLocaleLang('FR-CA'), 'fr');",
                "assertEq(resolveLocaleLang('en-US'), 'en');",
                "assertEq(resolveLocaleLang('de-DE'), 'en');",
                "assertEq(resolveLocaleLang('zh-CN'), 'en');",
                "assertEq(resolveLocaleLang(''), 'en');",
                "assertEq(resolveLocaleLang(null), 'en');",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            harness_path = Path(tmp) / "harness.mjs"
            harness_path.write_text(harness, encoding="utf-8")
            run_cmd = (
                ["node", str(harness_path)]
                if rt_name == "node"
                else ["deno", "run", str(harness_path)]
                if rt_name == "deno"
                else ["bun", "run", str(harness_path)]
            )
            proc = subprocess.run(run_cmd, capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    @unittest.skipUnless(shutil.which("node") is not None or shutil.which("deno") is not None, "node or deno runtime required for DOM interaction suite")
    def test_frontend_dom_interactions(self) -> None:
        dom_script = ROOT / "tests" / "test_frontend_dom.mjs"
        self.assertTrue(dom_script.is_file(), "tests/test_frontend_dom.mjs missing")
        cmd = ["node", str(dom_script)] if shutil.which("node") else ["deno", "run", "--allow-read", str(dom_script)]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("14/14 frontend DOM interaction tests passed.", proc.stdout)


if __name__ == "__main__":
    unittest.main()
