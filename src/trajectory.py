from __future__ import annotations

import hashlib
import math
import os
import re
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .discovery import (
    FILE_ARG_KEYS,
    PBTXT_TITLE_RE,
    UUID_DIR_RE,
    _SERVICE_TITLES_CACHE,
    _collect_session_candidates,
    _extract_file_info,
    _has_symlink_component,
    _path_to_file_uri,
    _safe_resolve_under,
    clear_discovery_caches,
    fetch_service_titles,
    get_brain_sources,
    locate_conversation,
    read_annotation_title,
    transcript_path_for,
    validate_conversation_id,
    validate_loopback_address,
)
from .parser import (
    COMPLETED_RE,
    CREATED_RE,
    DIFF_TOOLS,
    EXIT_CODE_RE,
    HEADER_STRIP_RE,
    ORCHESTRATION_TOOLS,
    SHELL_TOOLS,
    SUBAGENT_ID_RE,
    USER_REQ_RE,
    _JSONL_CACHE,
    _MAX_SUMMARY_CACHE,
    _SUBAGENTS_CACHE,
    _SUMMARY_CACHE,
    _build_diff_blocks,
    _cache_put,
    _cached_child_ids,
    _cap_json_value,
    _context_env_signature,
    _count_entry_errors,
    _decode_args,
    _detect_pending_action,
    _estimate_context_window,
    _extract_exit_code,
    _format_args_preview,
    _normalize_tool_calls,
    _pair_planner_tools,
    _resolve_context_window,
    _safe_int,
    _safe_str,
    _safe_tool_calls,
    _strip_headers,
    _truncate_text,
    clear_parser_caches,
    extract_tool_span,
    extract_user_title,
    find_spawned_subagents,
    load_jsonl,
    parse_ts,
)
from .redact import redact_secrets, redact_value
from .search import search_trajectory

_TRAJ_CACHE: OrderedDict[tuple[str, bool, bool], tuple[str, dict[str, Any]]] = OrderedDict()
_MAX_TRAJ_CACHE = 32
_PENDING_ACTION_STALE_S = 1800.0

__all__ = [
    "COMPLETED_RE",
    "CREATED_RE",
    "DIFF_TOOLS",
    "EXIT_CODE_RE",
    "FILE_ARG_KEYS",
    "HEADER_STRIP_RE",
    "ORCHESTRATION_TOOLS",
    "PBTXT_TITLE_RE",
    "SHELL_TOOLS",
    "SUBAGENT_ID_RE",
    "USER_REQ_RE",
    "UUID_DIR_RE",
    "_JSONL_CACHE",
    "_SERVICE_TITLES_CACHE",
    "_SUBAGENTS_CACHE",
    "_SUMMARY_CACHE",
    "_TRAJ_CACHE",
    "_build_diff_blocks",
    "_estimate_context_window",
    "_pair_planner_tools",
    "_path_to_file_uri",
    "_resolve_context_window",
    "_safe_int",
    "build_step_detail_from_entry",
    "build_trajectory",
    "clear_caches",
    "compute_trajectory_etag",
    "fetch_service_titles",
    "find_latest_conversation_id",
    "find_spawned_subagents",
    "get_brain_sources",
    "get_step_detail",
    "list_sessions",
    "load_jsonl",
    "locate_conversation",
    "read_annotation_title",
    "search_trajectory",
    "transcript_path_for",
    "validate_conversation_id",
    "validate_loopback_address",
]


def clear_caches() -> None:
    clear_parser_caches()
    clear_discovery_caches()
    _TRAJ_CACHE.clear()


def _summarize_session_file(cid: str, tp: Path) -> dict[str, Any] | None:
    try:
        st = tp.stat()
    except OSError:
        return None
    key = str(tp)
    sig = (st.st_mtime_ns, st.st_size)
    cached = _SUMMARY_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        _SUMMARY_CACHE.move_to_end(key)
        return cached[1]
    entries = load_jsonl(tp)
    if not entries:
        return None
    fallback_title = ""
    masked_fallback_title = ""
    model = ""
    turns = 0
    for e in entries:
        et = e.get("type")
        if et == "USER_INPUT":
            turns += 1
            if not fallback_title:
                raw_user = _safe_str(e.get("content"))
                fallback_title = extract_user_title(raw_user)
                masked_raw, _ = redact_secrets(raw_user)
                masked_fallback_title = extract_user_title(masked_raw)
        elif et == "PLANNER_RESPONSE" and e.get("model"):
            model = _safe_str(e["model"])
    child_ids: list[str] = []
    for sub_list in find_spawned_subagents(entries, parent_id=cid).values():
        for info in sub_list:
            child_ids.append(info["conversation_id"])
    summary = {
        "fallback_title": fallback_title,
        "masked_fallback_title": masked_fallback_title,
        "model": model,
        "turns_count": turns,
        "steps_count": len(entries),
        "child_ids": child_ids,
    }
    _cache_put(_SUMMARY_CACHE, key, (sig, summary), _MAX_SUMMARY_CACHE)
    return summary


def find_latest_conversation_id() -> str | None:
    candidates, _ = _collect_session_candidates("all")
    if not candidates:
        return None
    pool = candidates[:20]
    child_ids: set[str] = set()
    summaries: dict[str, dict[str, Any]] = {}
    for _, cid, _, tp, _ in pool:
        sm = _summarize_session_file(cid, tp)
        if sm:
            summaries[cid] = sm
            child_ids.update(sm["child_ids"])
    for _, cid, _, _, _ in pool:
        if cid not in child_ids and cid in summaries:
            return cid
    return pool[0][1]


def list_sessions(
    limit: int = 30,
    source_filter: str = "all",
    force_titles: bool = False,
    mask_secrets: bool = False,
) -> dict[str, Any]:
    candidates, sources_available = _collect_session_candidates(source_filter)
    if not candidates:
        return {
            "sessions": [],
            "active_conversation_id": None,
            "sources_available": sources_available,
        }

    scan_pool = candidates[: max(limit * 2, 40)]
    child_ids: set[str] = set()
    summaries: dict[str, dict[str, Any]] = {}
    for _, cid, _, tp, _ in scan_pool:
        sm = _summarize_session_file(cid, tp)
        if sm:
            summaries[cid] = sm
            child_ids.update(sm["child_ids"])

    now_ts = datetime.now(timezone.utc).timestamp()
    svc_titles = {} if os.environ.get("TRAJECTORY_BRAIN_DIR", "").strip() else fetch_service_titles(force=force_titles)
    sessions: list[dict[str, Any]] = []
    for mtime, cid, src, _, root in scan_pool:
        if cid in child_ids:
            continue
        sm = summaries.get(cid)
        if not sm:
            continue
        raw_title = read_annotation_title(cid, root_dir=root) or svc_titles.get(cid)
        if raw_title:
            title = redact_secrets(raw_title)[0] if mask_secrets else raw_title
        else:
            title = sm["masked_fallback_title"] if mask_secrets else sm["fallback_title"]
        sess_model = redact_secrets(sm["model"])[0] if (mask_secrets and sm["model"]) else sm["model"]
        sessions.append(
            {
                "conversation_id": cid,
                "title": title,
                "model": sess_model,
                "source": src,
                "turns_count": sm["turns_count"],
                "steps_count": sm["steps_count"],
                "is_live": (now_ts - mtime) < 20.0,
                "updated_at": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(),
            }
        )
        if len(sessions) >= limit:
            break

    return {
        "sessions": sessions,
        "active_conversation_id": sessions[0]["conversation_id"] if sessions else None,
        "sources_available": sources_available,
    }


def compute_trajectory_etag(conversation_id: str) -> tuple[str, float, str]:
    cid = validate_conversation_id(conversation_id)
    src, _, root_dir = locate_conversation(cid)
    path = transcript_path_for(cid)
    try:
        st = path.stat()
        max_mtime = st.st_mtime
        parts = [f"{cid}:{st.st_mtime_ns}:{st.st_size}"]
    except OSError:
        return f"{cid}:0:0", 0.0, src

    ann_dir = root_dir / "annotations"
    pbtxt = ann_dir / f"{cid}.pbtxt"
    has_ann_title = False
    try:
        if _has_symlink_component(pbtxt, root_dir):
            raise ValueError("Symlink rejected")
        resolved_ann = _safe_resolve_under(pbtxt, root_dir)
        ast = resolved_ann.stat()
        parts.append(f"ann:{ast.st_mtime_ns}:{ast.st_size}")
        has_ann_title = bool(read_annotation_title(cid, root_dir=root_dir))
    except (ValueError, OSError):
        parts.append("ann:0:0")
    if not has_ann_title and not os.environ.get("TRAJECTORY_BRAIN_DIR", "").strip():
        svc_title = fetch_service_titles(force=False).get(cid, "")
        if svc_title:
            parts.append(f"svctitle:{svc_title}")

    visited = {cid}

    def _collect_sub_sigs(target_cid: str, target_path: Path, depth: int) -> None:
        nonlocal max_mtime
        if depth > 5:
            return
        for sub_cid in _cached_child_ids(target_cid, target_path):
            if sub_cid in visited:
                continue
            visited.add(sub_cid)
            try:
                sp = transcript_path_for(sub_cid)
                sst = sp.stat()
                if sst.st_mtime > max_mtime:
                    max_mtime = sst.st_mtime
                parts.append(f"{sub_cid}:{sst.st_mtime_ns}:{sst.st_size}")
            except (OSError, ValueError):
                parts.append(f"{sub_cid}:0:0")
                continue
            _collect_sub_sigs(sub_cid, sp, depth + 1)

    _collect_sub_sigs(cid, path, 1)
    ctx_env = _context_env_signature()
    parts.append(f"ctx:{ctx_env[0]}:{ctx_env[1]}")
    digest = hashlib.blake2b("|".join(parts).encode("utf-8"), digest_size=12).hexdigest()
    return digest, max_mtime, src


def build_trajectory(
    conversation_id: str,
    check_file_exists: bool = True,
    mask_secrets: bool = False,
) -> dict[str, Any]:
    cid = validate_conversation_id(conversation_id)
    etag, mtime, src = compute_trajectory_etag(cid)
    cache_key = (cid, check_file_exists, mask_secrets)
    cached = _TRAJ_CACHE.get(cache_key)
    if cached is not None and cached[0] == etag:
        _TRAJ_CACHE.move_to_end(cache_key)
        now_ts = datetime.now(timezone.utc).timestamp()
        out = dict(cached[1])
        out["is_live"] = (now_ts - mtime) < 20.0 if mtime > 0 else False
        if mtime <= 0 or (now_ts - mtime) > _PENDING_ACTION_STALE_S:
            out["pending_action"] = None
        return out

    redacted_total = 0

    def _mask_count(text: str) -> tuple[str, int]:
        nonlocal redacted_total
        if not mask_secrets or not text:
            return text, 0
        masked, c = redact_secrets(text)
        redacted_total += c
        return masked, c

    def _compact_masked_count(raw: Any, limit: int = 260) -> tuple[str, int]:
        if raw is None or raw == "":
            return "", 0
        cleaned = _strip_headers(_safe_str(raw))
        c = 0
        if mask_secrets:
            cleaned, c = _mask_count(cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) > limit:
            return cleaned[:limit] + "…", c
        return cleaned, c

    _, _, root_dir = locate_conversation(cid)
    path = transcript_path_for(cid)
    entries = load_jsonl(path)
    paired_tools = _pair_planner_tools(entries)
    sub_map = find_spawned_subagents(entries, parent_id=cid)

    rows: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    turns_meta: dict[int, dict[str, Any]] = {}
    tool_stats_map: dict[str, dict[str, Any]] = {}
    turn_index = 0
    raw_ann_title = read_annotation_title(cid, root_dir=root_dir)
    if not raw_ann_title and not os.environ.get("TRAJECTORY_BRAIN_DIR", "").strip():
        raw_ann_title = fetch_service_titles().get(cid)
    title_from_annotation = bool(raw_ann_title)
    title, title_redacted_count = _mask_count(raw_ann_title or "")
    title_source_step: int | None = None
    model = ""
    model_source_step: int | None = None
    errors_total = 0

    def _ensure_turn_meta(tn: int, created_at: Any = None, prompt: str = "") -> dict[str, Any]:
        tm_cur = turns_meta.get(tn)
        if tm_cur is None:
            tm_cur = {
                "turn": tn,
                "prompt": prompt,
                "created_at": created_at if isinstance(created_at, str) else None,
                "steps": 0,
                "tools": 0,
                "subcalls": 0,
                "errors": 0,
                "duration_s": 0.0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "context_peak": 0,
            }
            turns_meta[tn] = tm_cur
        return tm_cur

    total_input = 0
    total_cache = 0
    total_output = 0
    context_peak = 0
    context_current = 0
    context_compacted_pending = False
    last_model_ts: float | None = None
    last_input = 0
    last_cache = 0
    has_model_tokens = False
    context_series: list[dict[str, Any]] = []

    session_start_ts: float | None = None
    session_end_ts: float | None = None

    def _track_bounds(s: float | None, e: float | None) -> None:
        nonlocal session_start_ts, session_end_ts
        if s is not None:
            if session_start_ts is None or s < session_start_ts:
                session_start_ts = s
            if session_end_ts is None or s > session_end_ts:
                session_end_ts = s
        if e is not None:
            if session_start_ts is None or e < session_start_ts:
                session_start_ts = e
            if session_end_ts is None or e > session_end_ts:
                session_end_ts = e

    for idx, entry in enumerate(entries):
        etype = entry.get("type")
        step_index = _safe_int(entry.get("step_index"), idx)
        created_raw = entry.get("created_at") if isinstance(entry.get("created_at"), str) else None
        ts = parse_ts(created_raw)
        truncated = bool(entry.get("truncated_fields"))
        step_status = _safe_str(entry.get("status")) or "DONE"

        if etype == "USER_INPUT":
            turn_index += 1
            masked_user_raw, c_user = _mask_count(_safe_str(entry.get("content")))
            prompt_title = extract_user_title(masked_user_raw)
            if not title and prompt_title:
                title = prompt_title
                title_redacted_count = c_user
                title_source_step = step_index
            tm = _ensure_turn_meta(turn_index, created_raw, prompt_title)
            tm["steps"] += 1
            s_ts = ts
            e_ts = ts + 0.35 if ts is not None else None
            _track_bounds(s_ts, e_ts)
            row_id = f"{cid}:{step_index}"
            rows.append(
                {
                    "id": row_id,
                    "conversation_id": cid,
                    "step_index": step_index,
                    "turn": turn_index,
                    "turn_start": True,
                    "kind": "user",
                    "badge": "USER",
                    "created_at": created_raw,
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": None,
                    "text": prompt_title,
                    "status": step_status,
                    "is_error": False,
                    "truncated": truncated,
                    "redacted_count": c_user,
                }
            )
            spans.append(
                {
                    "row_id": row_id,
                    "turn": turn_index,
                    "turn_start": True,
                    "lane": 0,
                    "kind": "user",
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": 0.35,
                    "is_error": False,
                    "label_kind": "user",
                    "label_detail": prompt_title[:56],
                }
            )

        elif etype == "PLANNER_RESPONSE":
            tcs = _safe_tool_calls(entry.get("tool_calls"))
            if entry.get("model"):
                model = _safe_str(entry["model"])
                model_source_step = step_index
            inp = max(0, _safe_int(entry.get("input_tokens"), 0))
            cache = max(0, _safe_int(entry.get("cache_read_tokens"), 0))
            out = max(0, _safe_int(entry.get("output_tokens"), 0))

            step_ctx = inp + cache
            comp_ts = parse_ts(entry.get("completed_at"))
            if step_ctx > 0:
                context_current = step_ctx
                context_compacted_pending = False
                has_model_tokens = True
                last_input = inp
                last_cache = cache
                model_ts = comp_ts if (comp_ts is not None and (ts is None or comp_ts >= ts)) else ts
                last_model_ts = model_ts
                if step_ctx > context_peak:
                    context_peak = step_ctx
                context_series.append(
                    {
                        "step_index": step_index,
                        "turn": turn_index,
                        "context_tokens": step_ctx,
                        "is_checkpoint": False,
                    }
                )
            total_input += inp
            total_cache += cache
            total_output += out

            dur: float | None = None
            dur_exact = False
            if ts is not None and comp_ts is not None and comp_ts >= ts:
                dur = round(comp_ts - ts, 2)
                dur_exact = True
            elif entry.get("duration_s") is not None and not isinstance(entry.get("duration_s"), bool):
                try:
                    raw_d = float(entry["duration_s"])
                    if math.isfinite(raw_d):
                        dur = round(max(0.0, raw_d), 2)
                        dur_exact = True
                except (TypeError, ValueError):
                    dur = None
            elif ts is not None and idx + 1 < len(entries):
                nxt = entries[idx + 1]
                if nxt.get("type") in ("GENERIC", "CHECKPOINT", "ERROR_MESSAGE"):
                    nxt_ts = parse_ts(nxt.get("created_at"))
                    if nxt_ts is None and nxt.get("type") == "GENERIC":
                        nxt_ts, _ = extract_tool_span(nxt.get("content"))
                    if nxt_ts is not None and nxt_ts >= ts:
                        dur = round(nxt_ts - ts, 2)

            s_ts = ts
            e_ts = (ts + (dur if dur is not None else 0.9)) if ts is not None else None
            _track_bounds(s_ts, e_ts)

            content_text, c_cont = _compact_masked_count(entry.get("content"), 260)
            thinking_text, c_think = _compact_masked_count(entry.get("thinking"), 260)
            row_redacted = c_cont + c_think
            tool_only = not content_text and bool(tcs)
            if content_text:
                text = content_text
            elif tool_only:
                text = ""
            elif thinking_text:
                text = thinking_text
            else:
                text = ""

            tok_s = (
                round(out / dur, 1)
                if dur and dur >= 0.5 and out > 0 and (dur_exact or dur <= 120.0)
                else None
            )
            tm = _ensure_turn_meta(turn_index, created_raw)
            tm["steps"] += 1
            tm["input_tokens"] += inp
            tm["cache_read_tokens"] += cache
            tm["output_tokens"] += out
            if step_ctx > tm["context_peak"]:
                tm["context_peak"] = step_ctx
            if dur:
                tm["duration_s"] = round(tm["duration_s"] + dur, 2)

            row_id = f"{cid}:{step_index}"
            raw_row_model = _safe_str(entry.get("model"))
            if raw_row_model:
                row_model, c_rm = _mask_count(raw_row_model)
                row_redacted += c_rm
            else:
                row_model = None
            rows.append(
                {
                    "id": row_id,
                    "conversation_id": cid,
                    "step_index": step_index,
                    "turn": turn_index,
                    "turn_start": False,
                    "kind": "assistant",
                    "badge": "ASSISTANT",
                    "created_at": created_raw,
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": dur,
                    "text": text,
                    "tool_only": tool_only,
                    "empty_response": not content_text and not tool_only and not thinking_text,
                    "model": row_model,
                    "tool_calls_count": len(tcs),
                    "tokens": {
                        "input": inp,
                        "cache": cache,
                        "output": out,
                        "tok_per_s": tok_s,
                    },
                    "status": step_status,
                    "is_error": False,
                    "truncated": truncated,
                    "redacted_count": row_redacted,
                }
            )
            spans.append(
                {
                    "row_id": row_id,
                    "turn": turn_index,
                    "turn_start": False,
                    "lane": 1,
                    "kind": "message",
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": max(dur or 0.9, 0.35),
                    "is_error": False,
                    "label_kind": "assistant",
                    "output_tokens": out,
                    "tok_per_s": tok_s,
                    "raw_duration_s": dur,
                }
            )

        elif etype == "GENERIC":
            tool_call = paired_tools.get(step_index)
            tool_name = _safe_str(tool_call.get("name")) or "tool" if tool_call else "tool"
            decoded_args = _decode_args(tool_call.get("args")) if tool_call else {}
            row_redacted = 0
            if mask_secrets and tool_call and isinstance(tool_call.get("args"), dict):
                masked_preview_args, c_args = redact_value(decoded_args)
                redacted_total += c_args
                row_redacted += c_args
                args_preview = _format_args_preview(
                    masked_preview_args if isinstance(masked_preview_args, dict) else {}
                )
            else:
                args_preview = _format_args_preview(tool_call.get("args")) if tool_call else "{}"
            file_path, file_name, file_uri = _extract_file_info(
                decoded_args, check_exists=check_file_exists
            )
            if mask_secrets and file_path:
                masked_fp, c_fp = redact_secrets(file_path)
                if c_fp > 0:
                    file_path = masked_fp
                    file_name = redact_secrets(file_name)[0] if file_name else None
                    file_uri = None
            raw_content = _safe_str(entry.get("content"))
            if step_status == "RUNNING" and "Tool is running as a background task" in raw_content:
                step_status = "DONE"
            exit_code = _extract_exit_code(raw_content) if tool_name in SHELL_TOOLS else None

            s_ts, e_ts = extract_tool_span(raw_content)
            if s_ts is None:
                s_ts = ts
            dur = round(e_ts - s_ts, 2) if (s_ts is not None and e_ts is not None and e_ts >= s_ts) else None
            if e_ts is None and s_ts is not None:
                e_ts = s_ts + (dur if dur is not None else 0.3)
            _track_bounds(s_ts, e_ts)

            err_text = _safe_str(entry.get("error")).strip()
            is_err = bool(err_text) or (exit_code is not None and exit_code != 0)
            result_preview, c_res = _compact_masked_count(f"Error: {err_text}" if err_text else raw_content, 260)
            row_redacted += c_res

            sub_list = sub_map.get(step_index) or []
            if is_err:
                errors_total += 1

            stat = tool_stats_map.setdefault(
                tool_name,
                {"name": tool_name, "count": 0, "errors": 0, "total_s": 0.0, "max_s": 0.0},
            )
            stat["count"] += 1
            if is_err:
                stat["errors"] += 1
            if dur is not None:
                stat["total_s"] = round(stat["total_s"] + dur, 2)
                if dur > stat["max_s"]:
                    stat["max_s"] = dur

            tm = _ensure_turn_meta(turn_index, created_raw)
            tm["steps"] += 1
            if sub_list:
                tm["subcalls"] += 1
            else:
                tm["tools"] += 1
            if is_err:
                tm["errors"] += 1
            if dur:
                tm["duration_s"] = round(tm["duration_s"] + dur, 2)

            row_id = f"{cid}:{step_index}"
            if sub_list:
                subagents_payload: list[dict[str, Any]] = []
                total_child_steps = 0
                total_child_errors = 0
                for sinfo in sub_list:
                    child_id = sinfo["conversation_id"]
                    try:
                        child_entries = load_jsonl(transcript_path_for(child_id))
                    except ValueError:
                        child_entries = []
                    c_steps = len(child_entries)
                    c_errors = _count_entry_errors(child_entries, parent_id=child_id, depth=1)
                    total_child_steps += c_steps
                    total_child_errors += c_errors
                    safe_role, c_role = _mask_count(sinfo["role"])
                    row_redacted += c_role
                    subagents_payload.append(
                        {
                            "conversation_id": child_id,
                            "role": safe_role,
                            "type_name": sinfo["type_name"],
                            "kind_tag": sinfo["kind_tag"],
                            "steps_count": c_steps,
                            "errors_count": c_errors,
                        }
                    )
                sub_err = is_err or total_child_errors > 0
                if total_child_errors > 0 and not is_err:
                    errors_total += 1
                    stat["errors"] += 1
                    tm["errors"] += 1
                primary = subagents_payload[0]
                role_label = (
                    primary["role"]
                    if len(subagents_payload) == 1
                    else f"{primary['role']} (+{len(subagents_payload) - 1})"
                )
                rows.append(
                    {
                        "id": row_id,
                        "conversation_id": cid,
                        "step_index": step_index,
                        "turn": turn_index,
                        "turn_start": False,
                        "kind": "subtool",
                        "badge": "SUB-TOOL",
                        "created_at": created_raw,
                        "start_ts": s_ts,
                        "end_ts": e_ts,
                        "duration_s": dur,
                        "tool_name": primary["type_name"],
                        "orchestration_tool": tool_name,
                        "args_preview": role_label,
                        "result_preview": "",
                        "child_steps": total_child_steps,
                        "child_errors": total_child_errors,
                        "status": step_status,
                        "is_error": sub_err,
                        "truncated": truncated,
                        "subagent": primary,
                        "subagents": subagents_payload,
                        "redacted_count": row_redacted,
                    }
                )
                spans.append(
                    {
                        "row_id": row_id,
                        "turn": turn_index,
                        "turn_start": False,
                        "lane": 2,
                        "kind": "subtool",
                        "start_ts": s_ts,
                        "end_ts": e_ts,
                        "duration_s": max(dur or 1.2, 0.4),
                        "is_error": sub_err,
                        "label_kind": "subtool",
                        "tool_name": role_label,
                        "child_steps": total_child_steps,
                        "child_errors": total_child_errors,
                        "raw_duration_s": dur,
                    }
                )
            else:
                rows.append(
                    {
                        "id": row_id,
                        "conversation_id": cid,
                        "step_index": step_index,
                        "turn": turn_index,
                        "turn_start": False,
                        "kind": "tool",
                        "badge": "TOOL",
                        "created_at": created_raw,
                        "start_ts": s_ts,
                        "end_ts": e_ts,
                        "duration_s": dur,
                        "tool_name": tool_name,
                        "args_preview": args_preview,
                        "result_preview": result_preview,
                        "file_path": file_path,
                        "file_name": file_name,
                        "file_uri": file_uri,
                        "exit_code": exit_code,
                        "status": step_status,
                        "is_error": is_err,
                        "truncated": truncated,
                        "redacted_count": row_redacted,
                    }
                )
                spans.append(
                    {
                        "row_id": row_id,
                        "turn": turn_index,
                        "turn_start": False,
                        "lane": 2,
                        "kind": "tool",
                        "start_ts": s_ts,
                        "end_ts": e_ts,
                        "duration_s": max(dur or 0.3, 0.25),
                        "is_error": is_err,
                        "label_kind": "tool",
                        "tool_name": tool_name,
                        "raw_duration_s": dur,
                    }
                )

        elif etype in ("CHECKPOINT", "SYSTEM_MESSAGE"):
            is_cp = etype == "CHECKPOINT"
            text, c_ctx = _compact_masked_count(entry.get("content"), 260)
            tm = _ensure_turn_meta(turn_index, created_raw)
            tm["steps"] += 1
            if is_cp:
                cp_in = max(0, _safe_int(entry.get("input_tokens"), 0))
                cp_cache = max(0, _safe_int(entry.get("cache_read_tokens"), 0))
                cp_out = max(0, _safe_int(entry.get("output_tokens"), 0))
                cp_ctx = cp_in + cp_cache
                if cp_in or cp_cache or cp_out:
                    total_input += cp_in
                    total_cache += cp_cache
                    total_output += cp_out
                    tm["input_tokens"] += cp_in
                    tm["cache_read_tokens"] += cp_cache
                    tm["output_tokens"] += cp_out
                    if cp_ctx > context_peak:
                        context_peak = cp_ctx
                    if cp_ctx > tm["context_peak"]:
                        tm["context_peak"] = cp_ctx
                context_compacted_pending = True
                context_series.append(
                    {
                        "step_index": step_index,
                        "turn": turn_index,
                        "context_tokens": context_current,
                        "is_checkpoint": True,
                    }
                )
            s_ts = ts
            e_ts = ts + 0.3 if ts is not None else None
            _track_bounds(s_ts, e_ts)
            row_id = f"{cid}:{step_index}"
            rows.append(
                {
                    "id": row_id,
                    "conversation_id": cid,
                    "step_index": step_index,
                    "turn": turn_index,
                    "turn_start": False,
                    "kind": "context",
                    "badge": "COMPACTED" if is_cp else "CONTEXT",
                    "is_checkpoint": is_cp,
                    "created_at": created_raw,
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": None,
                    "text": text,
                    "status": step_status,
                    "is_error": False,
                    "truncated": truncated,
                    "redacted_count": c_ctx,
                }
            )
            spans.append(
                {
                    "row_id": row_id,
                    "turn": turn_index,
                    "turn_start": False,
                    "lane": 0,
                    "kind": "context",
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": 0.3,
                    "is_error": False,
                    "label_kind": "checkpoint" if is_cp else "context",
                    "label_detail": text[:50],
                }
            )

        elif etype == "ERROR_MESSAGE":
            errors_total += 1
            err_msg, c_err = _compact_masked_count(entry.get("error") or entry.get("content"), 260)
            tm = _ensure_turn_meta(turn_index, created_raw)
            tm["steps"] += 1
            tm["errors"] += 1
            s_ts = ts
            e_ts = ts + 0.45 if ts is not None else None
            _track_bounds(s_ts, e_ts)
            row_id = f"{cid}:{step_index}"
            rows.append(
                {
                    "id": row_id,
                    "conversation_id": cid,
                    "step_index": step_index,
                    "turn": turn_index,
                    "turn_start": False,
                    "kind": "error",
                    "badge": "ERROR",
                    "created_at": created_raw,
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": None,
                    "text": err_msg,
                    "status": step_status,
                    "is_error": True,
                    "truncated": False,
                    "redacted_count": c_err,
                }
            )
            spans.append(
                {
                    "row_id": row_id,
                    "turn": turn_index,
                    "turn_start": False,
                    "lane": 2,
                    "kind": "tool",
                    "start_ts": s_ts,
                    "end_ts": e_ts,
                    "duration_s": 0.45,
                    "is_error": True,
                    "label_kind": "error",
                    "label_detail": err_msg[:56],
                }
            )

    tool_stats: list[dict[str, Any]] = []
    for st in tool_stats_map.values():
        st["avg_s"] = round(st["total_s"] / st["count"], 2) if st["count"] else 0.0
        tool_stats.append(st)
    tool_stats.sort(key=lambda x: (x["total_s"], x["errors"], x["count"]), reverse=True)

    now_ts = datetime.now(timezone.utc).timestamp()
    is_stale = (now_ts - mtime) > _PENDING_ACTION_STALE_S if mtime > 0 else True
    pending_action = None if is_stale else _detect_pending_action(entries, paired_tools)
    context_window_max, context_limit_source = _resolve_context_window(model)
    total_prompt = total_input + total_cache
    cache_hit_pct = round((total_cache / total_prompt) * 100.0, 1) if total_prompt > 0 else 0.0
    last_prompt = last_input + last_cache
    last_cache_hit_pct = (
        round((last_cache / last_prompt) * 100.0, 1)
        if has_model_tokens and last_prompt > 0
        else None
    )
    context_pct = (
        round((context_current / context_window_max) * 100.0, 1)
        if context_window_max > 0 and context_current > 0
        else 0.0
    )

    out_model, model_redacted_count = (
        redact_secrets(model) if (mask_secrets and model) else (model, 0)
    )

    result = {
        "conversation_id": cid,
        "source": src,
        "etag": etag,
        "title": title,
        "model": out_model,
        "is_live": (now_ts - mtime) < 20.0 if mtime > 0 else False,
        "session_start_ts": session_start_ts,
        "session_end_ts": session_end_ts,
        "pending_action": pending_action,
        "errors_count": errors_total,
        "token_summary": {
            "input_tokens": total_input,
            "cache_read_tokens": total_cache,
            "output_tokens": total_output,
            "total_tokens": total_input + total_cache + total_output,
            "cache_hit_pct": cache_hit_pct,
            "last_model_ts": last_model_ts,
            "last_input_tokens": last_input,
            "last_cache_read_tokens": last_cache,
            "last_cache_hit_pct": last_cache_hit_pct,
            "context_window_max": context_window_max,
            "context_limit_source": context_limit_source,
            "context_compacted_pending": context_compacted_pending,
            "context_peak_tokens": context_peak,
            "context_current_tokens": context_current,
            "context_pct": context_pct,
            "context_series": context_series[-120:],
        },
        "turns": list(turns_meta.values()),
        "tool_stats": tool_stats[:200],
        "spans": spans,
        "rows": rows,
        "redacted_count": redacted_total,
        "title_redacted_count": title_redacted_count,
        "title_from_annotation": title_from_annotation,
        "title_source_step": title_source_step,
        "model_redacted_count": model_redacted_count,
        "model_source_step": model_source_step,
    }
    _cache_put(_TRAJ_CACHE, cache_key, (etag, result), _MAX_TRAJ_CACHE)
    return result


def build_step_detail_from_entry(
    cid: str,
    match: dict[str, Any],
    step_index: int,
    paired_tc: dict[str, Any] | None,
    check_file_exists: bool = True,
    mask_secrets: bool = False,
    include_raw: bool = True,
) -> dict[str, Any]:
    redacted_total = 0

    def _cap(text: Any, limit: int = 80_000) -> str:
        nonlocal redacted_total
        s = _safe_str(text)
        if mask_secrets:
            s, c = redact_secrets(s)
            redacted_total += c
        return _truncate_text(s, limit)

    tool_name = _safe_str(paired_tc.get("name")) or None if paired_tc else None
    raw_args = _decode_args(paired_tc.get("args")) if paired_tc else {}
    file_path, file_name, file_uri = _extract_file_info(
        raw_args, check_exists=check_file_exists
    )
    normalized_calls = _normalize_tool_calls(_safe_tool_calls(match.get("tool_calls")))
    if mask_secrets:
        masked_args_obj, c_args = redact_value(raw_args)
        redacted_total += c_args
        decoded_args = masked_args_obj if isinstance(masked_args_obj, dict) else {}
        masked_calls_obj, c_calls = redact_value(normalized_calls)
        redacted_total += c_calls
        tool_calls = masked_calls_obj if isinstance(masked_calls_obj, list) else []
        if file_path:
            masked_fp, c_fp = redact_secrets(file_path)
            if c_fp > 0:
                file_path = masked_fp
                file_name = redact_secrets(file_name)[0] if file_name else None
                file_uri = None
    else:
        decoded_args = raw_args
        tool_calls = normalized_calls

    raw_content = _safe_str(match.get("content"))
    clean_content = _strip_headers(raw_content)
    if mask_secrets and clean_content:
        masked_clean_content, c_cont = redact_secrets(clean_content)
        redacted_total += c_cont
    else:
        masked_clean_content = clean_content

    diff_blocks: list[dict[str, Any]] = []
    if tool_name in DIFF_TOOLS:
        diff_blocks = _build_diff_blocks(decoded_args, tool_name=tool_name)

    command_info: dict[str, Any] | None = None
    if tool_name in SHELL_TOOLS:
        cmd_str = _safe_str(decoded_args.get("CommandLine") or decoded_args.get("command"))
        exit_code = _extract_exit_code(raw_content)
        out_clean = EXIT_CODE_RE.sub("", masked_clean_content, count=1).strip()
        if out_clean.startswith("Command output:"):
            out_clean = out_clean[len("Command output:") :].lstrip("\r\n")
        command_info = {
            "command": _truncate_text(cmd_str, 10_000),
            "exit_code": exit_code,
            "output": _truncate_text(out_clean, 60_000),
        }

    raw_entry: Any = None
    if include_raw:
        raw_source: dict[str, Any] = dict(match)
        if isinstance(raw_source.get("tool_calls"), list):
            raw_source["tool_calls"] = normalized_calls
        if mask_secrets:
            clean_raw, _ = redact_value(raw_source)
            raw_entry = _cap_json_value(clean_raw, 40_000)
        else:
            raw_entry = _cap_json_value(raw_source, 40_000)

    step_status = _safe_str(match.get("status")) or "DONE"
    if step_status == "RUNNING" and "Tool is running as a background task" in raw_content:
        step_status = "DONE"

    def _opt_token_int(val: Any) -> int | None:
        if isinstance(val, bool) or val is None:
            return None
        try:
            return max(0, int(val))
        except (TypeError, ValueError, OverflowError):
            return None

    def _opt_masked_meta(val: Any) -> str | None:
        nonlocal redacted_total
        if val is None:
            return None
        s = _safe_str(val)
        if not s:
            return None
        if mask_secrets:
            s, c = redact_secrets(s)
            redacted_total += c
        return _truncate_text(s, 512)

    return {
        "found": True,
        "conversation_id": cid,
        "step_index": step_index,
        "status": step_status,
        "type": _opt_masked_meta(match.get("type")),
        "source": _opt_masked_meta(match.get("source")),
        "created_at": match.get("created_at") if isinstance(match.get("created_at"), str) else None,
        "model": _opt_masked_meta(match.get("model")),
        "input_tokens": _opt_token_int(match.get("input_tokens")),
        "cache_read_tokens": _opt_token_int(match.get("cache_read_tokens")),
        "output_tokens": _opt_token_int(match.get("output_tokens")),
        "thinking": _cap(match.get("thinking"), 30_000) if match.get("thinking") else "",
        "content": _truncate_text(masked_clean_content, 80_000),
        "error": _cap(match.get("error"), 10_000) if match.get("error") else "",
        "tool_calls": tool_calls,
        "tool_name": tool_name,
        "tool_args": decoded_args,
        "file_path": file_path,
        "file_name": file_name,
        "file_uri": file_uri,
        "diff_blocks": diff_blocks,
        "command_info": command_info,
        "raw_entry": raw_entry,
        "redacted_count": redacted_total,
    }


def get_step_detail(
    conversation_id: str,
    step_index: int,
    check_file_exists: bool = True,
    mask_secrets: bool = False,
) -> dict[str, Any]:
    cid = validate_conversation_id(conversation_id)
    full_path = transcript_path_for(cid, full=True)
    try:
        path = full_path if full_path.is_file() else transcript_path_for(cid, full=False)
    except OSError:
        path = transcript_path_for(cid, full=False)
    entries = load_jsonl(path)
    paired_tools = _pair_planner_tools(entries)
    match: dict[str, Any] | None = None
    for idx, entry in enumerate(entries):
        if _safe_int(entry.get("step_index"), idx) == step_index:
            match = entry
            break
    if match is None:
        return {"found": False, "conversation_id": cid, "step_index": step_index}
    return build_step_detail_from_entry(
        cid,
        match,
        step_index,
        paired_tools.get(step_index),
        check_file_exists=check_file_exists,
        mask_secrets=mask_secrets,
    )
