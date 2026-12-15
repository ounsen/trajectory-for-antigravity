from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from .redact import redact_secrets
from .trajectory import (
    _pair_planner_tools,
    _path_to_file_uri,
    _safe_int,
    build_step_detail_from_entry,
    build_trajectory,
    load_jsonl,
    transcript_path_for,
    validate_conversation_id,
)

MAX_EXPORT_BYTES = 5 * 1024 * 1024
_DISK_EXPORT_WINDOW_S = 60.0
_MAX_DISK_EXPORTS_PER_WINDOW = 10
_DISK_EXPORT_TIMESTAMPS: deque[float] = deque()
_BACKTICK_RUN_RE = re.compile(r"`+")
_DETAILS_CLOSE_RE = re.compile(r"</(details)", re.IGNORECASE)
_XDG_DOWNLOAD_RE = re.compile(
    r"""^\s*XDG_DOWNLOAD_DIR\s*=\s*(?:"((?:\\.|[^"\\])*)"|'([^']*)'|([^#"'\s]+))\s*(?:#.*)?$"""
)
_HOME_VAR_RE = re.compile(r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])")
_WIN_DOWNLOADS_GUID = "{374DE290-123F-4565-9164-39C4925E467B}"
_AGY_DOWNLOAD_KEYS = (
    "browserDownloadLocation",
    "browserDownloadDirectory",
    "downloadLocation",
    "downloadDirectory",
    "browser_download_location",
    "browser_download_directory",
)

_LABELS = {
    "fr": {
        "heading": "Trajectoire",
        "untitled": "Session sans titre",
        "unknown": "inconnu",
        "colon": " : ",
        "model": "Modèle",
        "source": "Source",
        "turns": "Tours",
        "steps": "Étapes",
        "errors": "Erreurs",
        "error_singular": "erreur",
        "tokens": "Tokens",
        "cache": "Cache",
        "turn": "Tour",
        "error_tag": "ERREUR",
        "redacted_note": "{n} secret(s) masqué(s)",
        "subagent": "Sous-agent",
        "command": "Commande",
        "output": "Sortie",
        "diff": "Modifications",
        "thinking": "Raisonnement",
        "args": "Arguments",
        "tool_calls_note": "({n} appel(s) d'outil)",
        "truncated": "\n\n… [Export tronqué à 5 Mo]\n",
        "badges": {
            "user": "UTILISATEUR",
            "assistant": "ASSISTANT",
            "tool": "OUTIL",
            "subtool": "SOUS-OUTIL",
            "context": "CONTEXTE",
            "checkpoint": "COMPACTÉ",
            "error": "ERREUR",
        },
    },
    "en": {
        "heading": "Trajectory",
        "untitled": "Untitled session",
        "unknown": "unknown",
        "colon": ": ",
        "model": "Model",
        "source": "Source",
        "turns": "Turns",
        "steps": "Steps",
        "errors": "Errors",
        "error_singular": "error",
        "tokens": "Tokens",
        "cache": "Cache",
        "turn": "Turn",
        "error_tag": "ERROR",
        "redacted_note": "{n} secret(s) redacted",
        "subagent": "Subagent",
        "command": "Command",
        "output": "Output",
        "diff": "Changes",
        "thinking": "Thinking",
        "args": "Arguments",
        "tool_calls_note": "({n} tool call(s))",
        "truncated": "\n\n… [Export truncated at 5 MiB]\n",
        "badges": {
            "user": "USER",
            "assistant": "ASSISTANT",
            "tool": "TOOL",
            "subtool": "SUB-TOOL",
            "context": "CONTEXT",
            "checkpoint": "COMPACTED",
            "error": "ERROR",
        },
    },
}


def _disk_export_allowed() -> bool:
    val = os.environ.get("TRAJECTORY_ALLOW_DISK_EXPORT", "").strip().lower()
    return val not in ("0", "false", "no", "off")


def clear_export_rate_limit() -> None:
    _DISK_EXPORT_TIMESTAMPS.clear()


def _check_disk_rate_limit() -> None:
    now = time.monotonic()
    while _DISK_EXPORT_TIMESTAMPS and (now - _DISK_EXPORT_TIMESTAMPS[0]) >= _DISK_EXPORT_WINDOW_S:
        _DISK_EXPORT_TIMESTAMPS.popleft()
    if len(_DISK_EXPORT_TIMESTAMPS) >= _MAX_DISK_EXPORTS_PER_WINDOW:
        raise ValueError("Disk export rate limit exceeded; retry shortly")
    _DISK_EXPORT_TIMESTAMPS.append(now)


def _fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 0.9995:
        return f"{round(seconds * 1000)}ms"
    if seconds < 59.95:
        return f"{seconds:.1f}s"
    total_sec = round(seconds)
    if total_sec >= 3600:
        hours = total_sec // 3600
        mins = (total_sec % 3600) // 60
        return f"{hours}h{mins:02d}m"
    mins = total_sec // 60
    rem = total_sec % 60
    return f"{mins}m{rem:02d}s"


def _badge_label(row: dict[str, Any], labels: dict[str, Any]) -> str:
    b = labels["badges"]
    kind = row.get("kind")
    if kind == "context" and row.get("is_checkpoint"):
        return b["checkpoint"]
    return b.get(str(kind or ""), str(row.get("badge") or ""))


def _md_fenced_block(body: str, lang: str = "") -> str:
    runs = _BACKTICK_RUN_RE.findall(body)
    fence_len = max((len(r) for r in runs), default=0) + 1
    fence = "`" * max(3, fence_len)
    return f"  {fence}{lang}\n{body}\n  {fence}"


def _indent_block(text: str, prefix: str = "  ") -> str:
    return "\n".join(f"{prefix}{ln}" if ln else "" for ln in text.splitlines())


def _safe_details_body(text: str) -> str:
    neutralized = _DETAILS_CLOSE_RE.sub(r"&lt;/\1", text)
    return _md_fenced_block(neutralized, "text")


def _cap_utf8(text: str, max_bytes: int, suffix: str) -> tuple[str, bool]:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    suffix_bytes = suffix.encode("utf-8")
    cut = max(0, max_bytes - len(suffix_bytes))
    trimmed = encoded[:cut].decode("utf-8", errors="ignore")
    return trimmed + suffix, True


def _load_full_entries_index(cid: str) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    full_path = transcript_path_for(cid, full=True)
    try:
        path = full_path if full_path.is_file() else transcript_path_for(cid, full=False)
    except OSError:
        path = transcript_path_for(cid, full=False)
    entries = load_jsonl(path)
    paired_tools = _pair_planner_tools(entries)
    by_step = {_safe_int(e.get("step_index"), idx): e for idx, e in enumerate(entries)}
    return by_step, paired_tools


def _render_markdown_rows(
    cid: str,
    traj: dict[str, Any],
    mode: str,
    labels: dict[str, Any],
    include_subagents: bool,
    step_filter: set[int] | None,
    depth: int,
    visited: set[str],
    redact: bool,
    redaction_acc: list[int],
) -> list[str]:
    lines: list[str] = []
    heading_prefix = "#" * min(6, 2 + depth)
    rows = traj.get("rows") or []

    entries_by_step: dict[int, dict[str, Any]] = {}
    paired_tools: dict[int, dict[str, Any]] = {}
    if mode == "full" and (depth > 0 or step_filter is None or len(step_filter) > 0):
        entries_by_step, paired_tools = _load_full_entries_index(cid)

    last_turn: int | None = None
    for row in rows:
        if depth == 0 and step_filter is not None and row["step_index"] not in step_filter:
            continue
        row_turn = row.get("turn")
        if row.get("turn_start") or (row_turn is not None and row_turn != last_turn):
            lines.append(f"\n{heading_prefix} {labels['turn']} {row_turn}")
            last_turn = row_turn
        dur = f" ({_fmt_dur(row.get('duration_s'))})" if row.get("duration_s") is not None else ""
        badge = _badge_label(row, labels)
        err_tag = f" [{labels['error_tag']}]" if row.get("is_error") else ""

        if row["kind"] in ("tool", "subtool"):
            extra = ""
            if row.get("exit_code") is not None:
                extra = f" `exit {row['exit_code']}`"
            res_text = row.get("result_preview") or ""
            if row["kind"] == "subtool" and row.get("child_steps") is not None:
                res_text = f"{row['child_steps']} {labels['steps'].lower()}"
                if row.get("child_errors"):
                    err_word = labels["error_singular"] if row["child_errors"] == 1 else labels["errors"].lower()
                    res_text += f" · {row['child_errors']} {err_word}"
            lines.append(
                f"- **[{badge}]** `{row.get('tool_name') or 'tool'}`{dur}{extra}{err_tag} {row.get('args_preview') or ''} → {res_text}"
            )
        else:
            row_txt = row.get("text") or ""
            if not row_txt and row["kind"] == "assistant" and row.get("tool_only"):
                row_txt = labels["tool_calls_note"].format(n=row.get("tool_calls_count") or 0)
            lines.append(f"- **[{badge}]**{dur}{err_tag} {row_txt}".rstrip())

        row_red = int(row.get("redacted_count") or 0) if redact else 0
        if mode == "full":
            step_idx = row["step_index"]
            entry = entries_by_step.get(step_idx)
            det = (
                build_step_detail_from_entry(
                    cid,
                    entry,
                    step_idx,
                    paired_tools.get(step_idx),
                    check_file_exists=False,
                    mask_secrets=redact,
                    include_raw=False,
                )
                if entry is not None
                else {"found": False}
            )
            if redact:
                det_red = int(det.get("redacted_count") or 0) if det.get("found") else 0
                redaction_acc[0] += max(row_red, det_red)
            if det.get("found"):
                if det.get("error"):
                    lines.append(f"\n  **{labels['error_tag']}**\n{_md_fenced_block(det['error'], 'text')}")
                if det.get("command_info"):
                    ci = det["command_info"]
                    ec_txt = f" (exit {ci['exit_code']})" if ci.get("exit_code") is not None else ""
                    lines.append(f"\n  **{labels['command']}{ec_txt}**\n{_md_fenced_block(ci.get('command') or '', 'sh')}")
                    if ci.get("output"):
                        lines.append(f"\n  **{labels['output']}**\n{_md_fenced_block(ci['output'], 'text')}")
                elif det.get("diff_blocks"):
                    for blk in det["diff_blocks"]:
                        diff_lines: list[str] = []
                        for ln in blk.get("lines") or []:
                            sign = "+" if ln["kind"] == "add" else "-" if ln["kind"] == "del" else "" if ln["kind"] == "hunk" else " "
                            diff_lines.append(f"{sign}{ln['text']}")
                        lines.append(
                            f"\n  **{labels['diff']} (+{blk['added']} -{blk['removed']})**\n"
                            + _md_fenced_block("\n".join(diff_lines), "diff")
                        )
                elif row["kind"] == "assistant":
                    if det.get("content"):
                        lines.append(f"\n{_md_fenced_block(_indent_block(det['content']), 'markdown')}\n")
                    if det.get("thinking"):
                        lines.append(
                            f"\n  <details><summary>{labels['thinking']}</summary>\n\n"
                            + _safe_details_body(det["thinking"])
                            + "\n\n  </details>\n"
                        )
                elif row["kind"] == "user" and det.get("content"):
                    lines.append(f"\n{_md_fenced_block(det['content'][:4000], 'text')}")
                elif row["kind"] == "tool":
                    if det.get("tool_args"):
                        args_json = json.dumps(det["tool_args"], ensure_ascii=False, indent=2)[:4000]
                        lines.append(f"\n  **{labels['args']}**\n{_md_fenced_block(args_json, 'json')}")
                    if det.get("content") and len(det["content"]) > len(row.get("result_preview") or ""):
                        lines.append(f"\n{_md_fenced_block(det['content'][:8000], 'text')}")
        elif redact:
            redaction_acc[0] += row_red

        if include_subagents and row["kind"] == "subtool" and depth < 5:
            for sub in row.get("subagents") or []:
                sub_cid = sub.get("conversation_id")
                if not sub_cid or sub_cid in visited:
                    continue
                try:
                    validate_conversation_id(sub_cid)
                    sub_traj = build_trajectory(sub_cid, check_file_exists=False, mask_secrets=redact)
                except ValueError:
                    continue
                visited.add(sub_cid)
                sub_head = "#" * min(6, 3 + depth)
                lines.append(
                    f"\n{sub_head} {labels['subagent']} · {sub.get('role') or sub.get('type_name')} (`{sub_cid}`)"
                )
                lines.extend(
                    _render_markdown_rows(
                        sub_cid,
                        sub_traj,
                        mode,
                        labels,
                        include_subagents,
                        None,
                        depth + 1,
                        visited,
                        redact,
                        redaction_acc,
                    )
                )
    return lines


def _initial_title_redacted_count(traj: dict[str, Any], step_filter: set[int] | None, redact: bool) -> int:
    if not redact:
        return 0
    total = 0
    title_count = int(traj.get("title_redacted_count") or 0)
    if title_count:
        if traj.get("title_from_annotation"):
            total += title_count
        else:
            title_step = traj.get("title_source_step")
            if step_filter is not None and (title_step is None or title_step not in step_filter):
                total += title_count
    model_count = int(traj.get("model_redacted_count") or 0)
    if model_count and step_filter is not None:
        model_step = traj.get("model_source_step")
        if model_step is None or model_step not in step_filter:
            total += model_count
    return total


def _build_markdown(
    cid: str,
    mode: str,
    lang: str,
    redact: bool,
    include_subagents: bool,
    step_indices: list[int] | None,
) -> tuple[str, str, int, bool]:
    labels = _LABELS["fr" if str(lang).strip().lower().startswith("fr") else "en"]
    colon = labels["colon"]
    traj = build_trajectory(cid, check_file_exists=False, mask_secrets=redact)
    raw_title = traj.get("title") or labels["untitled"]
    title = re.sub(r"[\r\n]+", " ", raw_title).strip() or labels["untitled"]
    model = traj.get("model") or labels["unknown"]
    tsum = traj.get("token_summary") or {}
    step_filter = set(step_indices) if step_indices is not None else None
    redaction_acc = [_initial_title_redacted_count(traj, step_filter, redact)]
    traj_rows = traj.get("rows") or []
    if step_filter is not None:
        included_rows = [r for r in traj_rows if r["step_index"] in step_filter]
        included_steps = len(included_rows)
        turns_count = len({r.get("turn") for r in included_rows if r.get("turn") is not None})
        errors_count = sum(1 for r in included_rows if r.get("is_error"))
    else:
        included_steps = len(traj_rows)
        turns_count = len(traj.get("turns") or [])
        errors_count = int(traj.get("errors_count", 0))

    meta_parts = [
        f"{labels['model']}{colon}`{model}`",
        f"{labels['source']}{colon}`{traj.get('source', 'app').upper()}`",
        f"{labels['turns']}{colon}{turns_count}",
        f"{labels['steps']}{colon}{included_steps}",
        f"{labels['errors']}{colon}{errors_count}",
    ]
    if step_filter is None and tsum.get("total_tokens"):
        tok_part = (
            f"{labels['tokens']}{colon}In {tsum['input_tokens']:,} · "
            f"{labels['cache']} {tsum['cache_read_tokens']:,} ({tsum['cache_hit_pct']}%) · "
            f"Out {tsum['output_tokens']:,}"
        )
        meta_parts.append(tok_part)

    header = [f"# {labels['heading']} — {title}", "- " + " | ".join(meta_parts)]
    visited = {cid}
    body_lines = _render_markdown_rows(
        cid,
        traj,
        mode,
        labels,
        include_subagents,
        step_filter,
        0,
        visited,
        redact,
        redaction_acc,
    )
    raw_md = "\n".join(header + body_lines) + "\n"
    redacted_count = 0
    if redact:
        raw_md, extra_count = redact_secrets(raw_md)
        redacted_count = redaction_acc[0] + extra_count
        if redacted_count:
            note = labels["redacted_note"].format(n=redacted_count)
            md_lines = raw_md.split("\n", 2)
            if len(md_lines) >= 2:
                md_lines[1] = f"{md_lines[1]} | {note}"
                raw_md = "\n".join(md_lines)
    capped, truncated = _cap_utf8(raw_md, MAX_EXPORT_BYTES, labels["truncated"])
    return title, capped, redacted_count, truncated


def _is_unc_or_device_path(text: str) -> bool:
    return text.startswith("\\\\") or text.startswith("//")


def _validate_export_dir(raw: object, expand_env: bool = False) -> Path | None:
    if not isinstance(raw, (str, Path)):
        return None
    text = str(raw).strip()
    if not text or "\x00" in text or _is_unc_or_device_path(text):
        return None
    expanded = text
    if expand_env:
        home_str = str(Path.home())
        expanded = _HOME_VAR_RE.sub(lambda _: home_str, expanded)
        expanded = os.path.expandvars(expanded)
        expanded = os.path.expanduser(expanded)
    if not expanded or "\x00" in expanded or _is_unc_or_device_path(expanded):
        return None
    try:
        candidate = Path(expanded)
        if not candidate.is_absolute():
            return None
        if candidate.is_symlink() or not candidate.is_dir():
            return None
        resolved = candidate.resolve()
        if resolved.parent == resolved:
            return None
        if not os.access(resolved, os.W_OK):
            return None
        return resolved
    except OSError:
        return None


def _abs_env_dir(env_name: str) -> Path | None:
    raw = os.environ.get(env_name, "").strip()
    if not raw or "\x00" in raw or _is_unc_or_device_path(raw):
        return None
    p = Path(raw)
    return p if p.is_absolute() else None


def _antigravity_desktop_config_dir() -> Path | None:
    if sys.platform == "win32":
        appdata = _abs_env_dir("APPDATA")
        return (appdata / "Antigravity") if appdata else None
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Antigravity"
    base = _abs_env_dir("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return base / "Antigravity"


def _has_symlink_relative(path: Path, base: Path) -> bool:
    cur = path
    while True:
        if cur == base or cur.parent == cur:
            break
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        cur = cur.parent
    return False


def _read_json_file_safe(path: Path, base_dir: Path | None = None) -> dict[str, Any] | None:
    try:
        if base_dir is not None and _has_symlink_relative(path, base_dir):
            return None
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > MAX_EXPORT_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _read_antigravity_download_dir() -> Path | None:
    home = Path.home()
    cfg_path = home / ".gemini" / "config" / "config.json"
    cfg = _read_json_file_safe(cfg_path, base_dir=home)
    if cfg:
        user_settings = cfg.get("userSettings")
        if isinstance(user_settings, dict):
            for key in _AGY_DOWNLOAD_KEYS:
                found = _validate_export_dir(user_settings.get(key), expand_env=False)
                if found:
                    return found
            browser_cfg = user_settings.get("browser")
            if isinstance(browser_cfg, dict):
                for key in (*_AGY_DOWNLOAD_KEYS, "location"):
                    found = _validate_export_dir(browser_cfg.get(key), expand_env=False)
                    if found:
                        return found

    desktop_cfg = _antigravity_desktop_config_dir()
    if desktop_cfg and not desktop_cfg.is_symlink() and desktop_cfg.is_dir():
        pref_paths: list[Path] = []
        partitions_dir = desktop_cfg / "Partitions"
        if partitions_dir.is_dir() and not partitions_dir.is_symlink():
            anon_dir = partitions_dir / "hub-browser-anonymous"
            if not anon_dir.is_symlink() and anon_dir.is_dir():
                pref_paths.append(anon_dir / "Preferences")
            try:
                for child in sorted(partitions_dir.iterdir()):
                    if child == anon_dir or child.is_symlink() or not child.is_dir():
                        continue
                    pref_paths.append(child / "Preferences")
            except OSError:
                pass
        pref_paths.append(desktop_cfg / "Preferences")
        for pref_path in pref_paths:
            prefs = _read_json_file_safe(pref_path, base_dir=desktop_cfg)
            if not prefs:
                continue
            for section in ("download", "savefile"):
                sec_obj = prefs.get(section)
                if isinstance(sec_obj, dict):
                    found = _validate_export_dir(sec_obj.get("default_directory"), expand_env=False)
                    if found:
                        return found
    return None


def _read_windows_downloads_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            raw_val, _ = winreg.QueryValueEx(key, _WIN_DOWNLOADS_GUID)
            return _validate_export_dir(raw_val, expand_env=True)
    except OSError:
        return None


def _read_xdg_downloads_dir() -> Path | None:
    if sys.platform in ("win32", "darwin"):
        return None
    xdg_base = _abs_env_dir("XDG_CONFIG_HOME") or (Path.home() / ".config")
    user_dirs = xdg_base / "user-dirs.dirs"
    try:
        if xdg_base.is_symlink() or user_dirs.is_symlink() or not user_dirs.is_file():
            return None
        if user_dirs.stat().st_size > 256 * 1024:
            return None
        last_candidate: tuple[str, bool] | None = None
        for line in user_dirs.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _XDG_DOWNLOAD_RE.match(line)
            if not m:
                continue
            if m.group(1) is not None:
                val = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
                last_candidate = (val, True)
            elif m.group(2) is not None:
                last_candidate = (m.group(2), False)
            elif m.group(3) is not None:
                last_candidate = (m.group(3), True)
        if last_candidate is not None:
            return _validate_export_dir(last_candidate[0], expand_env=last_candidate[1])
    except OSError:
        return None
    return None


def _safe_export_dir() -> Path:
    raw_override = os.environ.get("TRAJECTORY_EXPORT_DIR", "").strip()
    if raw_override:
        env_override = _validate_export_dir(raw_override, expand_env=True)
        if not env_override:
            raise ValueError("Invalid TRAJECTORY_EXPORT_DIR")
        return env_override
    agy_dir = _read_antigravity_download_dir()
    if agy_dir:
        return agy_dir
    win_dir = _read_windows_downloads_dir()
    if win_dir:
        return win_dir
    xdg_dir = _read_xdg_downloads_dir()
    if xdg_dir:
        return xdg_dir
    default_dl = _validate_export_dir(Path.home() / "Downloads", expand_env=False)
    if default_dl:
        return default_dl
    home_dir = _validate_export_dir(Path.home(), expand_env=False)
    if home_dir:
        return home_dir
    raise ValueError("No writable export directory available")


def _write_exclusive_file(out_dir: Path, slug: str, ext: str, content: str) -> Path:
    if not out_dir.is_dir() or out_dir.is_symlink():
        raise ValueError("Invalid export directory")
    resolved_dir = out_dir.resolve()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    use_dir_fd = hasattr(os, "O_DIRECTORY") and sys.platform != "win32"
    dir_fd: int | None = None
    if use_dir_fd:
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        dir_fd = os.open(str(resolved_dir), dir_flags)
    try:
        for _ in range(16):
            suffix = secrets.token_hex(3)
            filename = f"trajectory-{slug}-{stamp}-{suffix}.{ext}"
            candidate = resolved_dir / filename
            if not candidate.resolve(strict=False).is_relative_to(resolved_dir):
                raise ValueError("Invalid export path")
            try:
                if dir_fd is not None:
                    fd = os.open(filename, flags, 0o600, dir_fd=dir_fd)
                else:
                    fd = os.open(str(candidate), flags, 0o600)
            except FileExistsError:
                continue
            fd_owned = True
            try:
                if dir_fd is None and candidate.is_symlink():
                    raise ValueError("Invalid export target")
                if hasattr(os, "fchmod"):
                    try:
                        os.fchmod(fd, 0o600)
                    except OSError:
                        pass
                fd_owned = False
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
            except Exception:
                if fd_owned:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                try:
                    if dir_fd is not None:
                        os.unlink(filename, dir_fd=dir_fd)
                    else:
                        candidate.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            return candidate
        raise OSError("Could not create unique export file")
    finally:
        if dir_fd is not None:
            try:
                os.close(dir_fd)
            except OSError:
                pass


def export_trajectory(
    conversation_id: str,
    export_format: str = "markdown",
    mode: str = "full",
    redact: bool = True,
    include_subagents: bool = True,
    step_indices: list[int] | None = None,
    lang: str = "en",
    save_to_disk: bool = False,
) -> dict[str, Any]:
    cid = validate_conversation_id(conversation_id)
    if export_format != "markdown":
        raise ValueError("Unsupported export format; only 'markdown' is supported")
    fmt = "markdown"
    md_mode = "summary" if mode == "summary" else "full"

    if save_to_disk:
        if not _disk_export_allowed():
            raise ValueError(
                "Disk export is disabled via TRAJECTORY_ALLOW_DISK_EXPORT=0"
            )
        _check_disk_rate_limit()

    title, content, redacted_count, truncated = _build_markdown(
        cid,
        mode=md_mode,
        lang=lang,
        redact=redact,
        include_subagents=include_subagents,
        step_indices=step_indices,
    )
    ext = "md"
    mime = "text/markdown"

    slug_source = title or "session"
    if redact:
        slug_source, _ = redact_secrets(slug_source)
        slug_source = slug_source.replace("[REDACTED]", "")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug_source.strip()).strip("-").lower()[:48] or "session"
    size_bytes = len(content.encode("utf-8"))
    if size_bytes > MAX_EXPORT_BYTES:
        raise ValueError("Export exceeds 5 MiB size limit")

    result: dict[str, Any] = {
        "format": fmt,
        "mode": md_mode,
        "mime_type": mime,
        "size_bytes": size_bytes,
        "redacted_count": redacted_count,
        "truncated": truncated,
        "saved": False,
    }

    if save_to_disk:
        out_dir = _safe_export_dir()
        out_path = _write_exclusive_file(out_dir, slug, ext, content)
        result["saved"] = True
        result["filename"] = out_path.name
        result["path"] = str(out_path)
        result["uri"] = _path_to_file_uri(str(out_path), check_exists=True)
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        result["filename"] = f"trajectory-{slug}-{stamp}.{ext}"
        result["content"] = content

    return result
