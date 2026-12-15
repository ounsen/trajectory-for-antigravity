from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from typing import Any

from .exporter import export_trajectory
from .trajectory import (
    _PENDING_ACTION_STALE_S,
    build_trajectory,
    compute_trajectory_etag,
    find_latest_conversation_id,
    get_step_detail,
    list_sessions,
    search_trajectory,
    validate_conversation_id,
)
from .ui_builder import build_app_html

SERVER_NAME = "trajectory"
SERVER_VERSION = "0.2.0"
APP_URI = "ui://trajectory/app.html"
APP_MIME = "text/html;profile=mcp-app"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_RPC_LINE_BYTES = 2 * 1024 * 1024

RESOURCE_META = {"ui": {"prefersBorder": False}}

ENTRYPOINT_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Trajectory"},
            {"type": "global", "title": "Trajectory"},
        ]
    },
}

APP_ONLY_META = {
    "ui": {"visibility": ["app"]},
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "open_trajectory",
        "title": "Trajectory",
        "description": "Opens the Trajectory debugger view (3-lane timeline, composable query bar, diffs, terminal, tokens and step ledger).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "_meta": ENTRYPOINT_META,
    },
    {
        "name": "app_list_sessions",
        "title": "Sessions",
        "description": "Lists available sessions across Desktop and CLI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 80, "default": 30},
                "source": {"type": "string", "enum": ["all", "app", "cli"], "default": "all"},
                "force_titles": {"type": "boolean", "default": False},
                "mask_secrets": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
        "_meta": APP_ONLY_META,
    },
    {
        "name": "app_get_trajectory",
        "title": "Load trajectory",
        "description": "Loads the structured trajectory for a session with ETag caching.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": ["string", "null"]},
                "if_none_match": {"type": ["string", "null"]},
                "mask_secrets": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
        "_meta": APP_ONLY_META,
    },
    {
        "name": "app_get_step_detail",
        "title": "Step detail",
        "description": "Loads full details for a single step (diff, command, output, thinking, raw JSON).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "step_index": {"type": "integer", "minimum": 0},
                "mask_secrets": {"type": "boolean", "default": True},
            },
            "required": ["conversation_id", "step_index"],
            "additionalProperties": False,
        },
        "_meta": APP_ONLY_META,
    },
    {
        "name": "app_search_trajectory",
        "title": "Search trajectory",
        "description": "Full-text search across transcript_full.jsonl and recursive subagents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "query": {"type": "string", "maxLength": 512},
                "include_subagents": {"type": "boolean", "default": True},
                "mask_secrets": {"type": "boolean", "default": True},
            },
            "required": ["conversation_id", "query"],
            "additionalProperties": False,
        },
        "_meta": APP_ONLY_META,
    },
    {
        "name": "app_export_trajectory",
        "title": "Export trajectory",
        "description": "Exports the trajectory as Markdown (full or summary) server-side.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "export_format": {"type": "string", "enum": ["markdown"], "default": "markdown"},
                "mode": {"type": "string", "enum": ["summary", "full"], "default": "full"},
                "redact": {"type": "boolean", "default": True},
                "include_subagents": {"type": "boolean", "default": True},
                "step_indices": {
                    "type": ["array", "null"],
                    "items": {"type": "integer", "minimum": 0},
                    "maxItems": 50000,
                },
                "lang": {"type": "string", "default": "en"},
                "save_to_disk": {
                    "type": "boolean",
                    "default": False,
                    "description": "Write export to the configured Downloads directory (set TRAJECTORY_ALLOW_DISK_EXPORT=0 to disable).",
                },
            },
            "required": ["conversation_id"],
            "additionalProperties": False,
        },
        "_meta": APP_ONLY_META,
    },
]

RESOURCE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "uri": APP_URI,
        "name": "Trajectory",
        "mimeType": APP_MIME,
        "_meta": RESOURCE_META,
    }
]


class InvalidParamsError(Exception):
    pass


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_valid_rpc_id(value: Any) -> bool:
    if value is None or isinstance(value, str):
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    return False


def _opt_str(
    args: dict[str, Any],
    key: str,
    default: str | None = None,
    allow_null: bool = False,
) -> str | None:
    if key not in args:
        return default
    val = args[key]
    if val is None:
        if allow_null:
            return default
        raise InvalidParamsError(f"Parameter '{key}' must be a string")
    if not isinstance(val, str):
        raise InvalidParamsError(f"Parameter '{key}' must be a string")
    return val


def _req_str(args: dict[str, Any], key: str) -> str:
    if key not in args or not isinstance(args[key], str):
        raise InvalidParamsError(f"Parameter '{key}' is required and must be a string")
    return args[key]


def _opt_int(args: dict[str, Any], key: str, default: int) -> int:
    if key not in args:
        return default
    val = args[key]
    if not _is_int(val):
        raise InvalidParamsError(f"Parameter '{key}' must be an integer")
    return val


def _req_int(args: dict[str, Any], key: str) -> int:
    if key not in args or not _is_int(args[key]):
        raise InvalidParamsError(f"Parameter '{key}' is required and must be an integer")
    return args[key]


def _opt_bool(args: dict[str, Any], key: str, default: bool) -> bool:
    if key not in args:
        return default
    val = args[key]
    if not isinstance(val, bool):
        raise InvalidParamsError(f"Parameter '{key}' must be a boolean")
    return val


def _check_allowed_keys(args: dict[str, Any], allowed: frozenset[str]) -> None:
    unknown = sorted(k for k in args if k not in allowed)
    if unknown:
        raise InvalidParamsError(f"Unknown parameter(s): {', '.join(unknown)}")


def _opt_enum(args: dict[str, Any], key: str, allowed: tuple[str, ...], default: str) -> str:
    if key not in args:
        return default
    val = args[key]
    if not isinstance(val, str) or val not in allowed:
        raise InvalidParamsError(f"Parameter '{key}' must be one of: {', '.join(allowed)}")
    return val


def _opt_int_list(args: dict[str, Any], key: str) -> list[int] | None:
    if key not in args or args[key] is None:
        return None
    val = args[key]
    if not isinstance(val, list) or not all(_is_int(item) and item >= 0 for item in val):
        raise InvalidParamsError(f"Parameter '{key}' must be a list of non-negative integers")
    return val


def _ok(text: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": data,
        "isError": False,
    }


def _err(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": message}],
        "structuredContent": {"error": message},
        "isError": True,
    }


def open_trajectory(conversation_id: str | None = None) -> dict[str, Any]:
    try:
        target_id = validate_conversation_id(conversation_id) if conversation_id else find_latest_conversation_id()
    except ValueError as exc:
        return _err(str(exc))

    summary = "Trajectory opened."
    if target_id:
        traj = build_trajectory(target_id, mask_secrets=True)
        tsum = traj.get("token_summary") or {}
        parts = [
            "Trajectory opened",
            f"{len(traj['turns'])} turns",
            f"{len(traj['rows'])} steps",
            f"{traj['errors_count']} error(s)",
        ]
        if tsum.get("total_tokens"):
            parts.append(f"{tsum['total_tokens']:,} tok")
        summary = " | ".join(parts)
    return _ok(summary, {"requested_conversation_id": target_id})


def app_list_sessions(
    limit: int = 30,
    source: str = "all",
    force_titles: bool = False,
    mask_secrets: bool = True,
) -> dict[str, Any]:
    safe_source = source if source in ("all", "app", "cli") else "all"
    data = list_sessions(
        limit=max(1, min(limit, 80)),
        source_filter=safe_source,
        force_titles=force_titles,
        mask_secrets=mask_secrets,
    )
    return _ok(json.dumps({"count": len(data["sessions"])}), data)


def app_get_trajectory(
    conversation_id: str | None = None,
    if_none_match: str | None = None,
    mask_secrets: bool = True,
) -> dict[str, Any]:
    try:
        target_id = validate_conversation_id(conversation_id) if conversation_id else find_latest_conversation_id()
    except ValueError as exc:
        return _err(str(exc))

    if not target_id:
        return _ok("No session found.", {"unchanged": False, "etag": None, "trajectory": None})

    base_etag, mtime, src = compute_trajectory_etag(target_id)
    etag = f"{base_etag}:m{int(mask_secrets)}"
    now_ts = datetime.now(timezone.utc).timestamp()
    is_live = (now_ts - mtime) < 20.0 if mtime > 0 else False
    pending_stale = (now_ts - mtime) > _PENDING_ACTION_STALE_S if mtime > 0 else True
    if if_none_match and if_none_match == etag:
        return _ok(
            "Unchanged.",
            {
                "unchanged": True,
                "etag": etag,
                "conversation_id": target_id,
                "source": src,
                "is_live": is_live,
                "pending_stale": pending_stale,
            },
        )

    traj = build_trajectory(target_id, mask_secrets=mask_secrets)
    return _ok(
        f"Trajectory {target_id}",
        {"unchanged": False, "etag": etag, "trajectory": traj},
    )


def app_get_step_detail(
    conversation_id: str,
    step_index: int,
    mask_secrets: bool = True,
) -> dict[str, Any]:
    try:
        cid = validate_conversation_id(conversation_id)
    except ValueError as exc:
        return _err(str(exc))
    if not _is_int(step_index) or step_index < 0:
        return _err("Invalid step_index")
    return _ok(f"Step {step_index}", get_step_detail(cid, step_index, mask_secrets=mask_secrets))


def app_search_trajectory(
    conversation_id: str,
    query: str,
    include_subagents: bool = True,
    mask_secrets: bool = True,
) -> dict[str, Any]:
    try:
        cid = validate_conversation_id(conversation_id)
    except ValueError as exc:
        return _err(str(exc))
    res = search_trajectory(cid, query, include_subagents=include_subagents, mask_secrets=mask_secrets)
    return _ok(f"{res['total_matches']} match(es)", res)


def app_export_trajectory(
    conversation_id: str,
    export_format: str = "markdown",
    mode: str = "full",
    redact: bool = True,
    include_subagents: bool = True,
    step_indices: list[int] | None = None,
    lang: str = "en",
    save_to_disk: bool = False,
) -> dict[str, Any]:
    try:
        cid = validate_conversation_id(conversation_id)
        safe_steps = [s for s in step_indices if _is_int(s) and s >= 0] if step_indices is not None else None
        res = export_trajectory(
            cid,
            export_format=export_format,
            mode=mode,
            redact=redact,
            include_subagents=include_subagents,
            step_indices=safe_steps,
            lang=lang,
            save_to_disk=save_to_disk,
        )
    except (ValueError, OSError) as exc:
        return _err(str(exc))
    label = f"Exported: {res['filename']}" if res.get("saved") else f"Generated: {res['filename']}"
    return _ok(label, res)


def _dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "open_trajectory":
        _check_allowed_keys(args, frozenset({"conversation_id"}))
        return open_trajectory(conversation_id=_opt_str(args, "conversation_id", allow_null=True))
    if name == "app_list_sessions":
        _check_allowed_keys(args, frozenset({"limit", "source", "force_titles", "mask_secrets"}))
        limit = _opt_int(args, "limit", 30)
        if not (1 <= limit <= 80):
            raise InvalidParamsError("Parameter 'limit' must be between 1 and 80")
        return app_list_sessions(
            limit=limit,
            source=_opt_enum(args, "source", ("all", "app", "cli"), "all"),
            force_titles=_opt_bool(args, "force_titles", False),
            mask_secrets=_opt_bool(args, "mask_secrets", True),
        )
    if name == "app_get_trajectory":
        _check_allowed_keys(args, frozenset({"conversation_id", "if_none_match", "mask_secrets"}))
        return app_get_trajectory(
            conversation_id=_opt_str(args, "conversation_id", allow_null=True),
            if_none_match=_opt_str(args, "if_none_match", allow_null=True),
            mask_secrets=_opt_bool(args, "mask_secrets", True),
        )
    if name == "app_get_step_detail":
        _check_allowed_keys(args, frozenset({"conversation_id", "step_index", "mask_secrets"}))
        step_index = _req_int(args, "step_index")
        if step_index < 0:
            raise InvalidParamsError("Parameter 'step_index' must be >= 0")
        return app_get_step_detail(
            conversation_id=_req_str(args, "conversation_id"),
            step_index=step_index,
            mask_secrets=_opt_bool(args, "mask_secrets", True),
        )
    if name == "app_search_trajectory":
        _check_allowed_keys(args, frozenset({"conversation_id", "query", "include_subagents", "mask_secrets"}))
        query = _req_str(args, "query")
        if len(query) > 512:
            raise InvalidParamsError("Parameter 'query' exceeds 512 characters")
        return app_search_trajectory(
            conversation_id=_req_str(args, "conversation_id"),
            query=query,
            include_subagents=_opt_bool(args, "include_subagents", True),
            mask_secrets=_opt_bool(args, "mask_secrets", True),
        )
    if name == "app_export_trajectory":
        _check_allowed_keys(
            args,
            frozenset(
                {
                    "conversation_id",
                    "export_format",
                    "mode",
                    "redact",
                    "include_subagents",
                    "step_indices",
                    "lang",
                    "save_to_disk",
                }
            ),
        )
        step_indices = _opt_int_list(args, "step_indices")
        if step_indices is not None and len(step_indices) > 50_000:
            raise InvalidParamsError("Parameter 'step_indices' exceeds 50000 items")
        return app_export_trajectory(
            conversation_id=_req_str(args, "conversation_id"),
            export_format=_opt_enum(args, "export_format", ("markdown",), "markdown"),
            mode=_opt_enum(args, "mode", ("summary", "full"), "full"),
            redact=_opt_bool(args, "redact", True),
            include_subagents=_opt_bool(args, "include_subagents", True),
            step_indices=step_indices,
            lang=_opt_str(args, "lang", "en") or "en",
            save_to_disk=_opt_bool(args, "save_to_disk", False),
        )
    raise InvalidParamsError(f"Unknown tool: {name}")


def _rpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_jsonrpc_message(msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    has_id = "id" in msg
    req_id = msg.get("id")
    if has_id and not _is_valid_rpc_id(req_id):
        return _rpc_error(None, -32600, "Invalid Request")
    if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str) or not msg["method"]:
        return _rpc_error(req_id if has_id else None, -32600, "Invalid Request")

    method = msg["method"]
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "Params must be an object") if has_id else None

    if not has_id:
        return None

    try:
        if method == "initialize":
            req_ver = params.get("protocolVersion")
            chosen = req_ver if req_ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
            return _rpc_result(
                req_id,
                {
                    "protocolVersion": chosen,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            )
        if method == "ping":
            return _rpc_result(req_id, {})
        if method == "tools/list":
            return _rpc_result(req_id, {"tools": TOOL_DEFINITIONS})
        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or not tool_name:
                raise InvalidParamsError("Missing tool name")
            if tool_args is None:
                tool_args = {}
            if not isinstance(tool_args, dict):
                raise InvalidParamsError("Tool arguments must be an object")
            return _rpc_result(req_id, _dispatch_tool(tool_name, tool_args))
        if method == "resources/list":
            return _rpc_result(req_id, {"resources": RESOURCE_DEFINITIONS})
        if method == "resources/templates/list":
            return _rpc_result(req_id, {"resourceTemplates": []})
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri:
                raise InvalidParamsError("Missing resource uri")
            if uri != APP_URI:
                return _rpc_error(req_id, -32002, f"Resource not found: {uri}")
            return _rpc_result(
                req_id,
                {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": APP_MIME,
                            "text": build_app_html(),
                            "_meta": RESOURCE_META,
                        }
                    ]
                },
            )
        return _rpc_error(req_id, -32601, f"Method not found: {method}")
    except InvalidParamsError as exc:
        return _rpc_error(req_id, -32602, str(exc))
    except Exception:
        return _rpc_error(req_id, -32603, "Internal server error")


def main() -> None:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        raw_line = stdin.readline(MAX_RPC_LINE_BYTES + 1)
        if not raw_line:
            break
        if len(raw_line) > MAX_RPC_LINE_BYTES and not raw_line.endswith(b"\n"):
            while True:
                discard = stdin.readline(65536)
                if not discard or discard.endswith(b"\n"):
                    break
            resp: dict[str, Any] | None = _rpc_error(None, -32600, "Request too large")
        else:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                resp = _rpc_error(None, -32700, "Parse error")
            else:
                resp = handle_jsonrpc_message(msg)
        if resp is not None:
            try:
                encoded = json.dumps(resp, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            except ValueError:
                err_resp = _rpc_error(resp.get("id") if isinstance(resp, dict) else None, -32603, "Internal server error")
                encoded = json.dumps(err_resp, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            payload = (encoded + "\n").encode("utf-8")
            stdout.write(payload)
            stdout.flush()


if __name__ == "__main__":
    main()
