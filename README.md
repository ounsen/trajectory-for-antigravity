<div align="center">

<img src="assets/logo.svg" alt="Trajectory Logo" width="84" />

# Trajectory

**Instrument-grade trajectory debugger & execution auditor for Google Antigravity — inspired by DeepSeek Harness's Trajectory view.**

[![Version](https://img.shields.io/badge/version-0.2.0-2563eb?style=flat-square)](plugin.json)
[![License](https://img.shields.io/badge/license-MIT-12b76a?style=flat-square)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/Python%20deps-0%20PyPI%20packages-10b981?style=flat-square)](#security--supply-chain)
[![MCP App](https://img.shields.io/badge/architecture-MCP%20App%20%28ext--apps%29%20%C2%B7%20Zero%20CDP-6366f1?style=flat-square)](#architecture)
[![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-64748b?style=flat-square)](#installation)
[![i18n](https://img.shields.io/badge/i18n-EN%20%7C%20FR-8b5cf6?style=flat-square)](#features)

[Why Trajectory](#why-trajectory) · [Preview](#preview) · [Features](#features) · [Query Syntax](#query-syntax) · [Architecture](#architecture) · [Installation](#installation) · [Usage](#usage) · [Security](#security--supply-chain) · [Development](#development--tests)

</div>

---

## Preview

![Trajectory overview — 3-lane timeline, token gauge, tool bottlenecks, execution ledger, and split inspector](docs/main.png)

---

## Why Trajectory

Inspired by the **Trajectory** view in **DeepSeek Harness**, **Trajectory** is an independent, community-built Chrome DevTools-style visual debugger for Google Antigravity — letting you inspect **what your agent actually did**: tool calls, file diffs, shell outputs, errors, thinking traces, and recursive subagent/swarm/workflow executions.

- **Standard MCP App (independent plugin, zero hacks)** — built on the open `@modelcontextprotocol/ext-apps` specification (not affiliated with or maintained by Google). Zero CDP injection, zero `app.asar` or `argv.json` patching, zero local proxy, zero background daemon, zero lifecycle hooks modifying your prompts.
- **Desktop 2.0 UI + CLI session visibility** — renders interactively inside **Antigravity Desktop 2.0** (Auxiliary Pane & Global sidebar) and automatically discovers sessions recorded by both Desktop (`~/.gemini/antigravity/brain`) and CLI `agy` (`~/.gemini/antigravity-cli/brain`), as well as custom `ANTIGRAVITY_APP_DATA_DIR` paths.
- **Minimal footprint & fail-closed redaction** — exposes `open_trajectory` as the model-facing entrypoint while UI data queries are tagged `visibility: ["app"]`, and server-side `app_*` tools default to `mask_secrets=true` (fail-closed defense-in-depth for MCP hosts such as `agy` CLI that do not filter `visibility: ["app"]`). Local disk exports write exclusively non-overwriting `.md` files into your configured Downloads folder (`TRAJECTORY_ALLOW_DISK_EXPORT=0` to disable disk writes completely).
- **Zero Python dependencies** — pure Python 3.12+ stdlib JSON-RPC 2.0 `stdio` server launched via `uv run --no-project --python ">=3.12"` with `-B` (no `pip install`, no `.venv`, no `__pycache__`; offline startup once Python 3.12+ is cached locally by `uv`).

---

## Features

### Timeline & Execution Ledger
- **3-lane timeline with 3 scale modes + Real-time zoom & pan** — `Duration`, `Real-time` (actual timestamps, stacked parallel sub-lanes, graduated time axis, mouse-wheel cursor zoom up to `5k×`, `Shift+drag` / middle-drag panning, and `+`/`-`/`1×` buttons for multi-day sessions), and `Equal`, with turn boundaries, dashed crosshair + tooltip, live scroll viewport sync, click-to-jump, keyboard navigation, and drag-to-select range filtering.
- **Virtualized 30 px execution ledger** — automatically switches to windowed DOM rendering on long sessions (200+ to 5,000+ steps) while keeping `HH:MM:SS` timestamps, status dots (`ok` / `error` / animated `running`), 2 px left error/selection rail, inline proportional duration bars, shell `exit` status pills (`run_command`, `bash`, `pwsh`), and recursive exploration of `invoke_subagent`, `/swarm` workers, and `run_workflow` runs instant and stutter-free.
- **Session stats & navigation history** — live step/tool/error/duration counters, `← →` visit history (`Alt+←` / `Alt+→`), and `Tokens / Cache % / Context window` gauge with live best-effort cache freshness indicator (`warm` / `uncertain` / `cold` / `compacted` + last-call hit tooltip), per-turn breakdown, `512K` default Gemini compaction ceiling (honoring `AGY_CLI_AUTO_COMPACT_OVERRIDE` and `TRAJECTORY_CONTEXT_LIMIT`), and compaction (`CHECKPOINT`) sparkline.

### Composable Query Bar & Full-Text Server Search
- **Structured filters + free-text search** — combine `tool:`, `kind:`, `status:`, `turn:`, `step:`, `ms:`, `exit:`, `args:`, `result:`, `error:`, negation (`-`), alternation (`|`), wildcards (`*`), and quoted phrases (`"..."`).
- **Live autocomplete & semantic chips** — session-aware suggestions with tool call counts (`↑↓`, `Tab` to complete, `Enter` to commit as color-coded chips, one-click `Clear` with `Undo`).
- **Deep server search** — free-text terms also scan untruncated `transcript_full.jsonl` payloads (`thinking`, full tool outputs/args) and nested subagents recursively.

### Unified Inspector & Native Integration
- **Clickable metadata chips** — click `Kind`, `Tool`, `Status`, `Turn`, or `Exit` chips at the top of the inspector to filter the ledger immediately.
- **Specialized views + Raw JSON** — unified red/green diffs (`edit_file`, `replace_file_content`, `multi_replace_file_content`, `write_file`), terminal command + `exit` pills, tabbed `Response / Thinking / Tool calls` with a sanitized `Raw / Markdown` toggle, and a syntax-highlighted searchable **`Raw (JSON)`** tab on every step.
- **Resizable split pane & native file opening** — drag or arrow-key the divider between ledger and inspector (double-click / `Enter` to reset) and open verified local workspace files directly inside Antigravity (`com.google.antigravity/toggle-aux-pane`).

### Secure Exports & Multi-Source Discovery
- **Server-side Markdown exports** — **Markdown · Full** (commands, diffs, tool arguments, errors, thinking, subagents), **Markdown · Summary** (compact one-line overview for huge sessions), and **Copy as Markdown** (instant clipboard copy), all with automatic secret redaction, 5 MiB size cap, `ui/download-file` host download support, and automatic fallback saving into your configured Downloads directory (honoring `TRAJECTORY_EXPORT_DIR`, Antigravity's `Settings → Browser → Download Location`, Windows Known Folder Downloads, Linux `XDG_DOWNLOAD_DIR`, and `~/Downloads`; set `TRAJECTORY_ALLOW_DISK_EXPORT=0` to disable disk writes and keep clipboard-only).

  <img src="docs/export_option.png" alt="Trajectory Markdown export menu with secret redaction and subagent options" width="760" />

- **Desktop + CLI multi-source** — auto-detects `ANTIGRAVITY_APP_DATA_DIR`, `~/.gemini/antigravity/brain` (`App`), and `~/.gemini/antigravity-cli/brain` (`CLI`) with an `All / App / CLI` switcher; optional override via `TRAJECTORY_BRAIN_DIR`.

  <img src="docs/All_App_CLI.png" alt="Desktop (App) and CLI multi-source session switcher" width="540" />

- **Adaptive Light/Dark theme & EN/FR i18n** — English by default, switches to French strictly when Antigravity reports `hostContext.locale` starting with `fr` (zero OS or browser locale probing), and respects `prefers-reduced-motion`.

---

## Query Syntax

Space-separated terms combine with **AND**. Prefix with `-` to negate, use `|` for OR inside a field value, `*` for wildcards, and `"..."` for phrases with spaces.

| Filter | Accepted Values | Examples |
| :--- | :--- | :--- |
| `kind:` (`type:`) | `user` · `assistant` (`message`) · `tool` · `subtool` · `context` · `compacted` · `error` | `kind:tool\|subtool`, `-kind:context` |
| `tool:` | Tool or orchestration tool name (wildcards `*` & alternation `\|`) | `tool:edit_*`, `-tool:read_file` |
| `status:` | `ok` · `error` · `running` | `status:error\|running` |
| `turn:` / `step:` | Number or inclusive range `A-B` | `turn:2`, `step:10-25` |
| `ms:` | Duration in ms (`>`, `>=`, `<`, `<=`, or `A-B`) | `ms:>1000`, `ms:200-1500` |
| `exit:` (`code:`) | Exit code integer or `*` (any shell exit code) | `exit:1`, `-exit:0`, `exit:*` |
| `args:` / `result:` / `error:` | Substring match on arguments/file paths, previews, or error rows | `args:app.js`, `error:timeout` |
| Bare word / `"phrase"` | Full-text search (local ledger + `transcript_full.jsonl` + subagents) | `refactor`, `"exit code"` |

---

## Architecture

Zero PyPI packages, zero npm packages, zero build step — the Python stdlib server assembles the self-contained MCP App UI HTML on demand with a fresh CSP nonce per render:

```text
trajectory/
├── plugin.json                # Antigravity plugin manifest (v0.2.0)
├── mcp_config.json            # stdio MCP server ("viewer") via uv + python -B
├── src/                       # Pure Python 3.12+ stdlib MCP App backend
│   ├── server.py              # JSON-RPC 2.0 loop, tool/resource schemas, strict validation
│   ├── discovery.py           # Multi-source brain discovery (Desktop + CLI), UUID/symlink/SSRF guards
│   ├── parser.py              # JSONL LRU caches, non-finite float guard, tool pairing, diff builder
│   ├── trajectory.py          # Session listing, ETag caching, trajectory & step detail assembly
│   ├── search.py              # Recursive full-text search across transcript_full.jsonl & subagents
│   ├── redact.py              # Strictly O(N) secret redaction (keys, tokens, JWTs, headers, dicts)
│   ├── exporter.py            # Hardened Markdown exports (full/summary) & OS/Antigravity Downloads path
│   └── ui_builder.py          # Single-pass HTML assembly + per-render CSP nonce
├── ui/                        # Zero-bundler browser UI
│   ├── template.html          # Semantic DOM layout & strict CSP header
│   ├── styles.css             # Adaptive Light/Dark theme & virtualized ledger styling
│   └── js/                    # Concatenated in order by ui_builder.py:
│       ├── i18n.js            # EN/FR dictionaries (hostContext.locale only)
│       ├── state.js           # Client state & clean session reset
│       ├── format.js          # Escaping, duration/axis tick formatters, safe Markdown/JSON rendering
│       ├── query.js           # Composable query tokenizer, AST evaluator & autocomplete
│       ├── timeline.js        # 3-lane layout, Real-time zoom (up to 5k×) & pan, range selection
│       ├── render.js          # Virtualized ledger (VIRT_THRESHOLD=200), tokens, bottlenecks, inspector
│       └── app.js             # MCP App bridge, polling, export actions, keyboard/pointer handlers
├── vendor/                    # Vendored @modelcontextprotocol/ext-apps@2.0.4 + zod@4.6.6 (SHA-256 pinned)
└── tests/                     # Python unittest suite + zero-dependency Node DOM interaction tests
```

---

## Installation

**Prerequisite:** [uv](https://docs.astral.sh/uv/) (Python 3.12+ is managed automatically by `uv`).  
Keep the plugin folder name as `trajectory`. **No `pip install`, `uv sync`, or install scripts are needed.**

> **Note on surfaces:** The interactive MCP App UI renders inside **Antigravity Desktop 2.0**. If you use `agy` CLI alongside Desktop 2.0, Trajectory automatically discovers and displays your CLI sessions in the Desktop UI via the `All / App / CLI` switcher.

### Option 1: Git Clone (Recommended)

```powershell
# Windows (PowerShell)
git clone --filter=blob:none --single-branch https://github.com/ounsen/trajectory-for-antigravity.git "$env:USERPROFILE\.gemini\config\plugins\trajectory"
```

```bash
# macOS / Linux
git clone --filter=blob:none --single-branch https://github.com/ounsen/trajectory-for-antigravity.git ~/.gemini/config/plugins/trajectory
```

### Option 2: Release ZIP

Download [`trajectory.zip`](https://github.com/ounsen/trajectory-for-antigravity/releases/latest/download/trajectory.zip) and extract it into `~/.gemini/config/plugins/` so the resulting directory path is `~/.gemini/config/plugins/trajectory`.

<details>
<summary>Windows PowerShell command for ZIP installation</summary>

```powershell
$pluginsDir = "$env:USERPROFILE\.gemini\config\plugins"
New-Item -ItemType Directory -Path $pluginsDir -Force | Out-Null
Invoke-WebRequest -Uri "https://github.com/ounsen/trajectory-for-antigravity/releases/latest/download/trajectory.zip" -OutFile "$env:TEMP\trajectory.zip"
Expand-Archive -Path "$env:TEMP\trajectory.zip" -DestinationPath $pluginsDir -Force
```

</details>

### Option 3: Antigravity CLI (`agy`) from a local clone

`agy plugin install` installs from a local plugin directory (or a registered marketplace):

```bash
git clone --filter=blob:none --single-branch https://github.com/ounsen/trajectory-for-antigravity.git /tmp/trajectory
agy plugin validate /tmp/trajectory --strict
agy plugin install /tmp/trajectory
agy plugin enable trajectory
```

Or ask Antigravity directly:

```text
Clone https://github.com/ounsen/trajectory-for-antigravity with --filter=blob:none --single-branch to ~/.gemini/config/plugins/trajectory and enable the trajectory plugin
```

### Updating & Uninstalling

<details>
<summary>Manual Git update and clean uninstall commands</summary>

**Update (Git clone):**
```powershell
# Windows (PowerShell)
git -C "$env:USERPROFILE\.gemini\config\plugins\trajectory" pull --ff-only
```
```bash
# macOS / Linux
git -C ~/.gemini/config/plugins/trajectory pull --ff-only
```
Then click **Refresh** next to `trajectory_viewer` in Antigravity's **MCP Servers** settings (or toggle the plugin off and back on).

**Uninstall:**
```bash
# Via CLI
agy plugin uninstall trajectory
```
Or delete the folder `~/.gemini/config/plugins/trajectory` directly (Windows: `Remove-Item -Recurse -Force "$env:USERPROFILE\.gemini\config\plugins\trajectory"`).

</details>

---

## Usage

1. Enable **`trajectory`** in Antigravity Desktop 2.0 under **Customizations → Plugins**.
2. Open it from the **Global sidebar** (`Trajectory`), from the conversation **Auxiliary Pane**, or simply ask Antigravity:
   > *"Open the Trajectory view for the current session"*
3. Use the top query bar (`/`) to filter by tool, error, latency, or full text, click any row to inspect diffs/commands/raw JSON, and click the export icon to download Markdown (Full or Summary) or copy Markdown directly.

---

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `/` | Focus query bar & open suggestions |
| `↑` / `↓` or `j` / `k` | Navigate steps & update inspector live |
| `←` / `→` *(on timeline)* | Step to previous / next timeline span |
| `Tab` / `Enter` *(in query bar)* | Autocomplete suggestion / commit filter chip |
| `Alt+←` / `Alt+→` | Navigate back / forward through visit & range history |
| `Esc` | Close suggestions / export menu / inspector, or clear active filters |
| Drag on timeline | Filter to a time/step range *(double-click or `Esc` to reset)* |
| Wheel or `+` / `-` / `0` *(Real-time timeline)* | Zoom in/out around cursor or reset zoom to `1×` |
| `Shift+drag` or middle-drag *(Real-time zoomed)* | Pan across zoomed Real-time timeline window |
| Drag split divider | Resize inspector width *(double-click, `Enter`, or arrow keys)* |

---

## Security & Supply Chain

- **Fail-closed secrets & hardened local exports**: all `app_*` server tools default to `mask_secrets=true` (defense-in-depth if an MCP host does not enforce `_meta.ui.visibility: ["app"]`). Disk exports write exclusively new `.md` files (`O_CREAT | O_EXCL | O_NOFOLLOW`, `0o600`, rate-limited, capped at 5 MiB, redacted by default) inside the validated Downloads directory (`TRAJECTORY_ALLOW_DISK_EXPORT=0` disables disk writes cleanly and falls back to clipboard).
- **Strict local isolation**: UUID-validated `conversation_id` + `Path.is_relative_to()` + full symlink-chain rejection anti-traversal, strict local-only `file://` URI validation rejecting SMB/UNC/`..`/NUL/external schemes, loopback-only `ANTIGRAVITY_LS_ADDRESS` with redirects and HTTP proxy disabled.
- **Linear-time anti-oracle secret redaction**: [`src/redact.py`](src/redact.py) scans PEM/PGP private keys (full/truncated/escaped) in strict $O(N)$ linear time and masks cloud & API tokens (`AWS_SECRET_ACCESS_KEY`, `OPENAI_API_KEY_*`, `sk-proj-*`, `sk-svcacct-*`, `sk-or-v1-*`, `whsec_*`, `gsk_*`, `SG.*`, GitHub/GitLab/Slack/npm/PyPI/HF), JWTs (including truncated 2-segment JWTs), URL credentials (including empty-user Redis URLs `redis://:pass@`), Azure SAS `sig=`, HTTP headers (`Authorization`, `Proxy-Authorization`, `Cookie`/`Set-Cookie`, `X-API-Key`), JSON-escaped & multiline quoted secrets, and sensitive dict keys **before** search matching, preview truncation, raw JSON capping, and export.
- **Randomized CSP nonces**: every HTML render generates a fresh `secrets.token_urlsafe(16)` nonce for `<style>` and `<script>` with `default-src 'none'`.
- **Verified vendored SDK & third-party licenses**: verify `vendor/ext-apps.bundle.js` (`@modelcontextprotocol/ext-apps@2.0.4` + `zod@4.6.6`) against [`vendor/VENDOR_MANIFEST.json`](vendor/VENDOR_MANIFEST.json) (see [`vendor/THIRD_PARTY_LICENSES.txt`](vendor/THIRD_PARTY_LICENSES.txt) for third-party notices):

```bash
python -c "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path('vendor/ext-apps.bundle.js').read_bytes()).hexdigest())"
```

---

## Development & Tests

Run the full test suite (Python stdlib `unittest` + automatic JS module syntax, pure helper, and zero-dependency Node DOM interaction tests in [`tests/test_frontend_dom.mjs`](tests/test_frontend_dom.mjs)) and validate the plugin manifest:

```bash
uv run --no-project --python ">=3.12" python -B -m unittest discover -s tests -v
agy plugin validate . --strict
```

Once Python 3.12+ is cached locally by `uv`, you can also run strictly offline with `--offline`:

```bash
uv run --no-project --python ">=3.12" --offline python -B -m unittest discover -s tests -v
```

Licensed under the [MIT License](LICENSE).
