from __future__ import annotations

import json
import re
from typing import Any

from .discovery import transcript_path_for, validate_conversation_id
from .parser import (
    _decode_args,
    _normalize_tool_calls,
    _pair_planner_tools,
    _safe_int,
    _safe_str,
    _safe_tool_calls,
    _strip_headers,
    find_spawned_subagents,
    load_jsonl,
)
from .redact import redact_secrets, redact_value


def _parse_search_terms(query: str) -> list[str]:
    terms: list[str] = []
    i = 0
    n = len(query)
    while i < n:
        while i < n and query[i].isspace():
            i += 1
        if i >= n:
            break
        buf: list[str] = []
        quote: str | None = None
        while i < n:
            ch = query[i]
            if quote:
                if ch == "\\" and i + 1 < n:
                    buf.append(query[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                    i += 1
                    continue
                buf.append(ch)
                i += 1
            else:
                if ch.isspace():
                    break
                if ch in ('"', "'"):
                    quote = ch
                    i += 1
                    continue
                buf.append(ch)
                i += 1
        token = "".join(buf).strip().lower()
        if token and token not in terms:
            terms.append(token)
    return terms


def _extract_snippet(text: str, query_lower: str, radius: int = 72) -> str:
    pos = text.lower().find(query_lower)
    if pos == -1:
        return ""
    start = max(0, pos - radius)
    end = min(len(text), pos + len(query_lower) + radius)
    snippet = re.sub(r"\s+", " ", text[start:end]).strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(text):
        snippet = snippet + "…"
    return snippet


def search_trajectory(
    conversation_id: str,
    query: str,
    include_subagents: bool = True,
    max_results: int = 200,
    mask_secrets: bool = False,
) -> dict[str, Any]:
    cid = validate_conversation_id(conversation_id)
    q = (query or "").strip()
    if not q:
        return {"query": "", "total_matches": 0, "matches": []}
    terms = _parse_search_terms(q)
    if not terms:
        return {"query": "", "total_matches": 0, "matches": []}
    matches: list[dict[str, Any]] = []
    visited: set[str] = set()

    def _scan(
        target_cid: str,
        parent_row_id: str | None,
        ancestors: list[str],
        ancestor_rows: list[str],
        depth: int,
    ) -> None:
        if depth > 5 or target_cid in visited or len(matches) >= max_results:
            return
        visited.add(target_cid)
        try:
            fp = transcript_path_for(target_cid, full=True)
            path = fp if fp.is_file() else transcript_path_for(target_cid, full=False)
        except (ValueError, OSError):
            return
        entries = load_jsonl(path)
        paired = _pair_planner_tools(entries)
        sub_map = find_spawned_subagents(entries, parent_id=target_cid)
        for idx, entry in enumerate(entries):
            if len(matches) >= max_results:
                return
            step_idx = _safe_int(entry.get("step_index"), idx)
            row_id = f"{target_cid}:{step_idx}"
            tc = paired.get(step_idx)

            def _iter_candidates() -> Any:
                if tc:
                    tname = _safe_str(tc.get("name"))
                    if tname:
                        yield "tool_name", redact_secrets(tname)[0] if mask_secrets else tname
                    if tc.get("args"):
                        args_obj: Any = _decode_args(tc.get("args"))
                        if mask_secrets:
                            args_obj, _ = redact_value(args_obj)
                        yield "args", json.dumps(args_obj, ensure_ascii=False)
                if entry.get("error"):
                    err_s = _safe_str(entry["error"])
                    yield "error", redact_secrets(err_s)[0] if mask_secrets else err_s
                if entry.get("content"):
                    cont_s = _strip_headers(_safe_str(entry["content"]))
                    yield "content", redact_secrets(cont_s)[0] if mask_secrets else cont_s
                if entry.get("thinking"):
                    think_s = _safe_str(entry["thinking"])
                    yield "thinking", redact_secrets(think_s)[0] if mask_secrets else think_s
                if entry.get("tool_calls"):
                    calls_obj: Any = _normalize_tool_calls(_safe_tool_calls(entry["tool_calls"]))
                    if mask_secrets:
                        calls_obj, _ = redact_value(calls_obj)
                    yield "tool_calls", json.dumps(calls_obj, ensure_ascii=False)

            matched_field: str | None = None
            matched_snippet = ""
            seen_terms: set[str] = set()
            fallback_field: str | None = None
            fallback_text = ""

            for field, text in _iter_candidates():
                text_low = text.lower()
                if all(term in text_low for term in terms):
                    matched_field = field
                    matched_snippet = _extract_snippet(text, terms[0])
                    break
                if len(terms) > 1:
                    for term in terms:
                        if term in text_low:
                            seen_terms.add(term)
                            if fallback_field is None:
                                fallback_field = field
                                fallback_text = text

            if matched_field is None and len(terms) > 1 and len(seen_terms) == len(terms) and fallback_field is not None:
                matched_field = fallback_field
                first_present = next((t for t in terms if t in fallback_text.lower()), terms[0])
                matched_snippet = _extract_snippet(fallback_text, first_present)

            if matched_field is not None:
                matches.append(
                    {
                        "row_id": row_id,
                        "conversation_id": target_cid,
                        "step_index": step_idx,
                        "parent_row_id": parent_row_id,
                        "ancestor_row_ids": list(ancestor_rows),
                        "ancestor_subagent_ids": list(ancestors),
                        "field": matched_field,
                        "snippet": matched_snippet,
                    }
                )

            if include_subagents and step_idx in sub_map:
                for sinfo in sub_map[step_idx]:
                    sub_cid = sinfo["conversation_id"]
                    _scan(
                        sub_cid,
                        parent_row_id or row_id,
                        ancestors + [sub_cid],
                        ancestor_rows + [row_id],
                        depth + 1,
                    )

    _scan(cid, None, [], [], 0)
    return {
        "query": q,
        "total_matches": len(matches),
        "matches": matches,
    }
