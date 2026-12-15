from __future__ import annotations

import difflib
import json
import math
import os
import re
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .discovery import FILE_ARG_KEYS, transcript_path_for

CREATED_RE = re.compile(r"Created At:\s*([^\r\n]+)")
COMPLETED_RE = re.compile(r"Completed At:\s*([^\r\n]+)")
USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
SUBAGENT_ID_RE = re.compile(
    r'(?:"(?:conversationId|conversation_id|workerId|worker_conversation_id)"\s*:\s*"|conversation://)([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})'
)
HEADER_STRIP_RE = re.compile(r"^(?:Created At:[^\r\n]*\r?\n|Completed At:[^\r\n]*\r?\n)+")
EXIT_CODE_RE = re.compile(r"Command exited with code (-?\d+)\.?")

SHELL_TOOLS = frozenset({"run_command", "pwsh", "bash", "execute_command", "shell"})
DIFF_TOOLS = frozenset(
    {
        "edit_file",
        "edit",
        "replace_file_content",
        "multi_replace_file_content",
        "write_file",
        "write_to_file",
    }
)
ORCHESTRATION_TOOLS = frozenset({"invoke_subagent", "swarm", "run_workflow"})

_JSONL_CACHE: OrderedDict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = OrderedDict()
_SUMMARY_CACHE: OrderedDict[str, tuple[tuple[int, int], dict[str, Any]]] = OrderedDict()
_SUBAGENTS_CACHE: OrderedDict[str, tuple[tuple[int, int], list[str]]] = OrderedDict()

_MAX_JSONL_CACHE = 128
_MAX_SUMMARY_CACHE = 256
_MAX_SUBAGENTS_CACHE = 256

_DEFAULT_CONTEXT_WINDOWS: tuple[tuple[str, int], ...] = (
    ("gemini", 512_000),
    ("claude", 200_000),
    ("gpt-5", 200_000),
)
_ABSOLUTE_MAX_CONTEXT_WINDOWS: tuple[tuple[str, int], ...] = (
    ("gemini", 1_000_000),
    ("claude", 200_000),
    ("gpt-5", 200_000),
)
_OPENAI_REASONING_RE = re.compile(r"(?:^|[^a-z0-9])o[134](?:$|[^a-z0-9])")
_CTX_INT_RE = re.compile(r"^\s*(\d+)\s*$")
_CTX_UNIT_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([kKmM])\s*$")
_CTX_PCT_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")
_MIN_CONTEXT_OVERRIDE = 1_000
_MAX_CONTEXT_OVERRIDE = 10_000_000


def clear_parser_caches() -> None:
    _JSONL_CACHE.clear()
    _SUMMARY_CACHE.clear()
    _SUBAGENTS_CACHE.clear()


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    return val if isinstance(val, str) else str(val)


def _safe_tool_calls(val: Any) -> list[dict[str, Any]]:
    if not isinstance(val, list):
        return []
    return [tc for tc in val if isinstance(tc, dict)]


def _cache_put(cache: OrderedDict[Any, Any], key: Any, value: Any, max_size: int) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


def parse_ts(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = dt.timestamp()
        return ts if math.isfinite(ts) else None
    except (ValueError, OSError, OverflowError):
        return None


def extract_tool_span(content: Any) -> tuple[float | None, float | None]:
    if not isinstance(content, str) or not content:
        return None, None
    head = content[:360]
    cm = CREATED_RE.search(head)
    fm = COMPLETED_RE.search(head)
    start = parse_ts(cm.group(1)) if cm else None
    end = parse_ts(fm.group(1)) if fm else None
    return start, end


def extract_user_title(raw: str | None) -> str:
    if not raw:
        return ""
    m = USER_REQ_RE.search(raw)
    text = m.group(1) if m else raw
    for line in text.splitlines():
        clean = line.strip()
        if clean and not clean.startswith("<"):
            return clean[:96] + ("…" if len(clean) > 96 else "")
    return ""


def _safe_parse_float(raw: str) -> float | None:
    v = float(raw)
    return v if math.isfinite(v) else None


def _unquote(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    s = value.strip()
    if not s:
        return ""
    if (s[0] == '"' and s[-1] == '"') or (s[0] in "[{" and s[-1] in "]}"):
        try:
            return json.loads(s, parse_constant=lambda _: None, parse_float=_safe_parse_float)
        except (json.JSONDecodeError, ValueError):
            pass
    return s


def _decode_args(args: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(args, dict):
        return {}
    return {k: _unquote(v) for k, v in args.items()}


def _normalize_tool_calls(tool_calls: Any) -> list[Any]:
    if not isinstance(tool_calls, list):
        return []
    out: list[Any] = []
    for item in tool_calls:
        if isinstance(item, dict) and isinstance(item.get("args"), dict):
            copied = dict(item)
            copied["args"] = _decode_args(item["args"])
            out.append(copied)
        else:
            out.append(item)
    return out


def _cap_json_value(value: Any, max_str: int = 40_000, depth: int = 0) -> Any:
    if depth >= 8:
        return "…"
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, str):
        if len(value) > max_str:
            return value[:max_str] + f"\n… [truncated at {max_str} chars]"
        return value
    if isinstance(value, list):
        capped = [_cap_json_value(item, max_str, depth + 1) for item in value[:200]]
        if len(value) > 200:
            capped.append(f"… [{len(value) - 200} more items]")
        return capped
    if isinstance(value, dict):
        return {str(k): _cap_json_value(v, max_str, depth + 1) for k, v in value.items()}
    return value


def _extract_exit_code(content: str | None) -> int | None:
    if not content:
        return None
    m = EXIT_CODE_RE.search(content[:500])
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _strip_headers(text: str | None) -> str:
    if not text:
        return ""
    return HEADER_STRIP_RE.sub("", text).strip()


def _format_args_preview(args: dict[str, Any] | None) -> str:
    if not args:
        return "{}"
    parts: list[str] = []
    for k, v in list(args.items())[:4]:
        val = _unquote(v)
        s = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val)
        s = re.sub(r"\s+", " ", s)
        if len(s) > 46:
            s = s[:46] + "…"
        parts.append(f'"{k}": "{s}"')
    suffix = ", …" if len(args) > 4 else ""
    return "{" + ", ".join(parts) + suffix + "}"


def _build_diff_blocks(
    decoded_args: dict[str, Any], tool_name: str | None = None
) -> list[dict[str, Any]]:
    pairs: list[tuple[str, str, bool]] = []
    edits = decoded_args.get("Edits")
    chunks = decoded_args.get("ReplacementChunks")
    if isinstance(edits, list):
        for item in edits:
            if isinstance(item, dict):
                pairs.append((str(item.get("Target") or ""), str(item.get("Replacement") or ""), False))
    elif isinstance(chunks, list):
        for item in chunks:
            if isinstance(item, dict):
                pairs.append(
                    (
                        str(item.get("TargetContent") or ""),
                        str(item.get("ReplacementContent") or ""),
                        False,
                    )
                )
    elif "TargetContent" in decoded_args or "ReplacementContent" in decoded_args:
        pairs.append(
            (
                str(decoded_args.get("TargetContent") or ""),
                str(decoded_args.get("ReplacementContent") or ""),
                False,
            )
        )
    elif "Target" in decoded_args or "Replacement" in decoded_args:
        pairs.append((str(decoded_args.get("Target") or ""), str(decoded_args.get("Replacement") or ""), False))
    elif "old_string" in decoded_args or "new_string" in decoded_args:
        pairs.append((str(decoded_args.get("old_string") or ""), str(decoded_args.get("new_string") or ""), False))
    elif tool_name in ("write_file", "write_to_file"):
        body = decoded_args.get("Content")
        if body is None:
            body = decoded_args.get("CodeContent")
        if body is None:
            body = decoded_args.get("content")
        if body is not None:
            pairs.append(("", str(body), True))

    blocks: list[dict[str, Any]] = []
    for old_text, new_text, is_new in pairs:
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()
        lines: list[dict[str, str]] = []
        added = 0
        removed = 0
        truncated = False
        if is_new:
            added = len(new_lines)
            for ln in new_lines[:400]:
                lines.append({"kind": "add", "text": ln})
            truncated = len(new_lines) > 400
        else:
            raw_diff = list(difflib.unified_diff(old_lines, new_lines, lineterm="", n=3))
            for dl in raw_diff[2:]:
                if dl.startswith("@@"):
                    lines.append({"kind": "hunk", "text": dl})
                elif dl.startswith("+"):
                    added += 1
                    lines.append({"kind": "add", "text": dl[1:]})
                elif dl.startswith("-"):
                    removed += 1
                    lines.append({"kind": "del", "text": dl[1:]})
                else:
                    lines.append({"kind": "ctx", "text": dl[1:] if dl.startswith(" ") else dl})
            if not lines and (old_lines or new_lines):
                for ln in old_lines[:40]:
                    removed += 1
                    lines.append({"kind": "del", "text": ln})
                for ln in new_lines[:40]:
                    added += 1
                    lines.append({"kind": "add", "text": ln})
            truncated = len(lines) > 400
            lines = lines[:400]
        blocks.append(
            {
                "added": added,
                "removed": removed,
                "is_new_file": is_new,
                "truncated": truncated,
                "lines": lines,
            }
        )
    return blocks


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        st = path.stat()
    except OSError:
        return []
    key = str(path)
    sig = (st.st_mtime_ns, st.st_size)
    cached = _JSONL_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        _JSONL_CACHE.move_to_end(key)
        return cached[1]
    entries: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s, parse_constant=lambda _: None, parse_float=_safe_parse_float)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(obj, dict):
                    entries.append(obj)
    except OSError:
        return []
    _cache_put(_JSONL_CACHE, key, (sig, entries), _MAX_JSONL_CACHE)
    return entries


def _heuristic_pair_score(tc: dict[str, Any], ge: dict[str, Any]) -> int:
    name = str(tc.get("name") or "")
    body = _strip_headers(str(ge.get("content") or ""))
    head = body[:300]
    args = _decode_args(tc.get("args"))
    score = 0
    if name in SHELL_TOOLS:
        if (
            "Command exited with code" in head
            or "Command output:" in head
            or "Command is running" in head
            or "Tool is running as a background task" in head
        ):
            score += 6
    elif name in ("read_file", "view_file"):
        if (
            head.startswith("Showing lines ")
            or head.startswith("Partial read (")
            or "File not found" in head
            or "Binary file" in head
        ):
            score += 5
    elif name in DIFF_TOOLS:
        fname = None
        for k in FILE_ARG_KEYS:
            v = args.get(k)
            if isinstance(v, str) and v.strip():
                fname = v.replace("\\", "/").rstrip("/").split("/")[-1]
                break
        if fname and fname in head:
            score += 5
        if (
            head.startswith("Made ")
            or head.startswith("Created file")
            or head.startswith("Edited ")
            or head.startswith("Successfully ")
        ):
            score += 4
    elif name == "invoke_subagent":
        if SUBAGENT_ID_RE.search(body):
            score += 7
            role = str(args.get("Role") or "")
            if role and role in body:
                score += 2
    elif name == "swarm":
        if "swarm" in head.lower() or "worker" in head.lower() or SUBAGENT_ID_RE.search(body):
            score += 5
    elif name == "run_workflow":
        if "workflow" in head.lower() or SUBAGENT_ID_RE.search(body):
            score += 4
    elif name in ("update_focus", "update_steps"):
        if body.strip() == "OK":
            score += 5
    elif name in ("grep_search", "find_by_name", "search_web"):
        if "match" in head.lower() or "http" in head.lower() or "result" in head.lower():
            score += 2
    return score


def _pair_planner_tools(entries: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    paired: dict[int, dict[str, Any]] = {}
    n = len(entries)
    i = 0
    while i < n:
        entry = entries[i]
        if entry.get("type") != "PLANNER_RESPONSE":
            i += 1
            continue
        tool_calls = _safe_tool_calls(entry.get("tool_calls"))
        j = i + 1
        generics: list[tuple[int, dict[str, Any]]] = []
        while j < n:
            et = entries[j].get("type")
            if et in ("PLANNER_RESPONSE", "USER_INPUT"):
                break
            if et == "GENERIC":
                generics.append((_safe_int(entries[j].get("step_index"), j), entries[j]))
            j += 1

        if tool_calls and generics:
            used_tc: set[int] = set()
            used_ge: set[int] = set()

            for g_idx, (step_idx, ge) in enumerate(generics):
                ge_id = ge.get("tool_call_id") or ge.get("call_id")
                if not ge_id:
                    continue
                for t_idx, tc in enumerate(tool_calls):
                    if t_idx in used_tc:
                        continue
                    tc_id = tc.get("id") or tc.get("tool_call_id") or tc.get("call_id")
                    if tc_id and str(tc_id) == str(ge_id):
                        paired[step_idx] = tc
                        used_tc.add(t_idx)
                        used_ge.add(g_idx)
                        break

            for g_idx, (step_idx, ge) in enumerate(generics):
                if g_idx in used_ge:
                    continue
                ge_name = ge.get("tool_name") or ge.get("name")
                if not ge_name:
                    continue
                for t_idx, tc in enumerate(tool_calls):
                    if t_idx in used_tc:
                        continue
                    if tc.get("name") == ge_name:
                        paired[step_idx] = tc
                        used_tc.add(t_idx)
                        used_ge.add(g_idx)
                        break

            rem_t = [idx for idx in range(len(tool_calls)) if idx not in used_tc]
            rem_g = [idx for idx in range(len(generics)) if idx not in used_ge]
            if len(rem_t) > 1 and len(rem_g) > 1:
                scored: list[tuple[int, int, int, int]] = []
                for g_idx in rem_g:
                    _, ge = generics[g_idx]
                    for t_idx in rem_t:
                        sc = _heuristic_pair_score(tool_calls[t_idx], ge)
                        if sc >= 4:
                            dist = abs(g_idx - t_idx)
                            scored.append((sc, -dist, -g_idx, -t_idx))
                scored.sort(reverse=True)
                for _, _, neg_g, neg_t in scored:
                    g_idx = -neg_g
                    t_idx = -neg_t
                    if g_idx in used_ge or t_idx in used_tc:
                        continue
                    step_idx = generics[g_idx][0]
                    paired[step_idx] = tool_calls[t_idx]
                    used_ge.add(g_idx)
                    used_tc.add(t_idx)

            final_t = [idx for idx in range(len(tool_calls)) if idx not in used_tc]
            final_g = [idx for idx in range(len(generics)) if idx not in used_ge]
            for g_idx, t_idx in zip(final_g, final_t):
                paired[generics[g_idx][0]] = tool_calls[t_idx]

        i = j
    return paired


def _extract_child_ids_from_text(text: str, parent_id: str | None = None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for m in SUBAGENT_ID_RE.finditer(text or ""):
        cid = m.group(1)
        if cid == parent_id or cid in seen:
            continue
        seen.add(cid)
        out.append(cid)
    return out


def find_spawned_subagents(
    entries: list[dict[str, Any]], parent_id: str | None = None
) -> dict[int, list[dict[str, Any]]]:
    paired = _pair_planner_tools(entries)
    mapping: dict[int, list[dict[str, Any]]] = {}
    for idx, entry in enumerate(entries):
        if entry.get("type") != "GENERIC":
            continue
        step_idx = _safe_int(entry.get("step_index"), idx)
        tc = paired.get(step_idx)
        if not tc:
            continue
        tname = str(tc.get("name") or "")
        if tname not in ORCHESTRATION_TOOLS:
            continue
        content = str(entry.get("content") or "")
        cids = _extract_child_ids_from_text(content, parent_id=parent_id)
        if not cids:
            continue
        args = _decode_args(tc.get("args"))
        items: list[dict[str, Any]] = []
        for pos, cid in enumerate(cids):
            if tname == "invoke_subagent":
                type_name = str(args.get("TypeName") or "subagent")
                role = str(args.get("Role") or type_name)
                kind_tag = "subagent"
                model_req = str(args.get("Model") or "inherit")
            elif tname == "swarm":
                base_name = str(args.get("name") or "worker")
                role = f"{base_name}-{pos + 1}" if len(cids) > 1 else base_name
                type_name = "swarm"
                kind_tag = "swarm"
                model_req = str(args.get("model") or "inherit")
            else:
                desc = str(args.get("Description") or "").strip()
                sp = str(args.get("ScriptPath") or "").strip()
                role = desc or (Path(sp).name if sp else "workflow")
                type_name = "workflow"
                kind_tag = "workflow"
                model_req = "inherit"
            items.append(
                {
                    "conversation_id": cid,
                    "role": role,
                    "type_name": type_name,
                    "kind_tag": kind_tag,
                    "model_requested": model_req,
                }
            )
        if items:
            mapping[step_idx] = items
    return mapping


def _cached_child_ids(target_cid: str, target_path: Path) -> list[str]:
    try:
        st = target_path.stat()
    except OSError:
        return []
    key = str(target_path)
    sig = (st.st_mtime_ns, st.st_size)
    cached = _SUBAGENTS_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        _SUBAGENTS_CACHE.move_to_end(key)
        return cached[1]
    entries = load_jsonl(target_path)
    sub_map = find_spawned_subagents(entries, parent_id=target_cid)
    cids: list[str] = []
    seen: set[str] = set()
    for sub_list in sub_map.values():
        for info in sub_list:
            sub_cid = info["conversation_id"]
            if sub_cid not in seen:
                seen.add(sub_cid)
                cids.append(sub_cid)
    _cache_put(_SUBAGENTS_CACHE, key, (sig, cids), _MAX_SUBAGENTS_CACHE)
    return cids


def _count_entry_errors(
    entries: list[dict[str, Any]],
    parent_id: str | None = None,
    depth: int = 0,
    visited: set[str] | None = None,
) -> int:
    paired = _pair_planner_tools(entries)
    sub_map = find_spawned_subagents(entries, parent_id=parent_id) if depth < 5 else {}
    seen = visited if visited is not None else ({parent_id} if parent_id else set())
    errs = 0
    for idx, ce in enumerate(entries):
        et = ce.get("type")
        if et == "ERROR_MESSAGE":
            errs += 1
        elif et == "GENERIC":
            if str(ce.get("error") or "").strip():
                errs += 1
                continue
            step_idx = _safe_int(ce.get("step_index"), idx)
            tc = paired.get(step_idx)
            tname = tc.get("name") if tc else None
            if tname in SHELL_TOOLS:
                ec = _extract_exit_code(str(ce.get("content") or ""))
                if ec is not None and ec != 0:
                    errs += 1
                    continue
            if depth < 5 and step_idx in sub_map:
                nested_has_err = False
                for sinfo in sub_map[step_idx]:
                    sub_cid = sinfo["conversation_id"]
                    if sub_cid in seen:
                        continue
                    seen.add(sub_cid)
                    try:
                        sub_entries = load_jsonl(transcript_path_for(sub_cid))
                    except ValueError:
                        continue
                    if _count_entry_errors(sub_entries, parent_id=sub_cid, depth=depth + 1, visited=seen) > 0:
                        nested_has_err = True
                if nested_has_err:
                    errs += 1
    return errs


def _lookup_context_table(
    model: str | None, table: tuple[tuple[str, int], ...], fallback: int
) -> int:
    m = (model or "").strip().lower()
    if not m:
        return fallback
    for token, ctx_max in table:
        if token in m:
            return ctx_max
    if _OPENAI_REASONING_RE.search(m):
        return 200_000
    return fallback


def _native_context_window(model: str | None) -> int:
    m = (model or "").strip().lower()
    if not m:
        return 128_000
    if "gemini" in m and "neon" in m:
        return 512_000
    return _lookup_context_table(m, _ABSOLUTE_MAX_CONTEXT_WINDOWS, 128_000)


def _parse_context_limit_override(
    raw: str | None,
    base_window: int,
    max_window: int | None = None,
) -> int | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s or len(s) > 32:
        return None
    parsed: int | None = None
    m_pct = _CTX_PCT_RE.match(s)
    if m_pct:
        try:
            pct = float(m_pct.group(1))
        except ValueError:
            return None
        if not math.isfinite(pct) or pct <= 0.0 or pct > 100.0:
            return None
        val = base_window * (pct / 100.0)
        if not math.isfinite(val):
            return None
        parsed = int(round(val))
    else:
        m_unit = _CTX_UNIT_RE.match(s)
        if m_unit:
            try:
                num = float(m_unit.group(1))
            except ValueError:
                return None
            if not math.isfinite(num) or num <= 0.0:
                return None
            mult = 1_000.0 if m_unit.group(2).lower() == "k" else 1_000_000.0
            val = num * mult
            if not math.isfinite(val):
                return None
            parsed = int(round(val))
        else:
            m_int = _CTX_INT_RE.match(s)
            if not m_int:
                return None
            try:
                parsed = int(m_int.group(1))
            except ValueError:
                return None
    if parsed is None or parsed < _MIN_CONTEXT_OVERRIDE or parsed > _MAX_CONTEXT_OVERRIDE:
        return None
    if max_window is not None and parsed > max_window:
        return max_window
    return parsed


def _context_env_signature() -> tuple[str, str]:
    return (
        os.environ.get("TRAJECTORY_CONTEXT_LIMIT", "").strip(),
        os.environ.get("AGY_CLI_AUTO_COMPACT_OVERRIDE", "").strip(),
    )


def _resolve_context_window(model: str | None) -> tuple[int, str]:
    default_limit = _lookup_context_table(model, _DEFAULT_CONTEXT_WINDOWS, 128_000)
    native_base = _native_context_window(model)
    abs_cap = _lookup_context_table(model, _ABSOLUTE_MAX_CONTEXT_WINDOWS, 0)
    max_for_agy = abs_cap if abs_cap > 0 else None

    traj_raw, agy_raw = _context_env_signature()
    if traj_raw:
        parsed = _parse_context_limit_override(traj_raw, base_window=native_base, max_window=None)
        if parsed is not None:
            return parsed, "TRAJECTORY_CONTEXT_LIMIT"
    if agy_raw:
        parsed = _parse_context_limit_override(agy_raw, base_window=native_base, max_window=max_for_agy)
        if parsed is not None:
            return parsed, "AGY_CLI_AUTO_COMPACT_OVERRIDE"
    return default_limit, "default"


def _estimate_context_window(model: str | None) -> int:
    limit, _ = _resolve_context_window(model)
    return limit


def _format_pending_tool_label(tool_call: dict[str, Any]) -> tuple[str, bool]:
    name = str(tool_call.get("name") or "tool")
    args = _decode_args(tool_call.get("args"))
    if name == "call_mcp_tool":
        srv = str(args.get("ServerName") or "").strip()
        tn = str(args.get("ToolName") or "").strip()
        label = f"{srv}/{tn}" if (srv and tn) else name
        return label, True
    needs_user = (
        name in ("run_command", "ask_question", "edit_file", "write_file", "call_mcp_tool")
        or name.startswith("mcp_")
    )
    return name, needs_user


def _detect_pending_action(
    entries: list[dict[str, Any]], paired_tools: dict[int, dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    if not entries:
        return None
    if paired_tools is None:
        paired_tools = _pair_planner_tools(entries)
    last_planner_idx = -1
    for i in range(len(entries) - 1, -1, -1):
        if entries[i].get("type") == "PLANNER_RESPONSE":
            last_planner_idx = i
            break
    if last_planner_idx == -1:
        return None
    for j in range(last_planner_idx + 1, len(entries)):
        if entries[j].get("type") in ("USER_INPUT", "ERROR_MESSAGE"):
            return None

    planner = entries[last_planner_idx]
    tool_calls = _safe_tool_calls(planner.get("tool_calls"))
    if not tool_calls:
        return None

    trailing_generics = [
        (_safe_int(e.get("step_index"), last_planner_idx + 1 + offset), e)
        for offset, e in enumerate(entries[last_planner_idx + 1 :])
        if e.get("type") == "GENERIC"
    ]
    for step_idx, ge in trailing_generics:
        if _safe_str(ge.get("status")) == "RUNNING":
            content = _safe_str(ge.get("content"))
            if "Tool is running as a background task" in content:
                continue
            tc = paired_tools.get(step_idx) or {"name": "tool"}
            label, needs_user = _format_pending_tool_label(tc)
            return {
                "step_index": step_idx,
                "tool_name": label,
                "needs_user": needs_user,
            }

    if len(trailing_generics) < len(tool_calls):
        matched_ids = {id(paired_tools[si]) for si, _ in trailing_generics if si in paired_tools}
        next_tc = next((tc for tc in tool_calls if id(tc) not in matched_ids), tool_calls[len(trailing_generics)])
        label, needs_user = _format_pending_tool_label(next_tc)
        return {
            "step_index": _safe_int(planner.get("step_index"), last_planner_idx),
            "tool_name": label,
            "needs_user": needs_user,
        }

    return None


def _truncate_text(s: str, limit: int) -> str:
    if len(s) > limit:
        return s[:limit] + f"\n… [truncated at {limit} chars]"
    return s
