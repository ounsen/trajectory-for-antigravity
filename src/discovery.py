from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

UUID_DIR_RE = re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
PBTXT_TITLE_RE = re.compile(r'(?m)^\s*title\s*:\s*"((?:\\.|[^"\\])*)"')
FILE_ARG_KEYS = ("Path", "file_path", "path", "TargetFile", "AbsolutePath", "FilePath")

_SERVICE_TITLES_CACHE: dict[str, Any] = {"key": None, "ts": 0.0, "data": {}}
_SERVICE_TITLES_TTL = 30.0
_MAX_SERVICE_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_ANNOTATION_BYTES = 1 * 1024 * 1024


def clear_discovery_caches() -> None:
    _SERVICE_TITLES_CACHE["key"] = None
    _SERVICE_TITLES_CACHE["ts"] = 0.0
    _SERVICE_TITLES_CACHE["data"] = {}


def validate_conversation_id(conversation_id: str) -> str:
    if not isinstance(conversation_id, str):
        raise ValueError("Invalid conversation_id")
    cid = conversation_id.strip()
    if not UUID_DIR_RE.fullmatch(cid):
        raise ValueError("Invalid conversation_id")
    return cid


def _has_symlink_component(target: Path, base_dir: Path) -> bool:
    cur = target
    while True:
        if cur == base_dir or cur.parent == cur:
            break
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        cur = cur.parent
    return False


def _safe_resolve_under(target: Path, base_dir: Path) -> Path:
    base_resolved = base_dir.resolve()
    target_resolved = target.resolve()
    if not target_resolved.is_relative_to(base_resolved):
        raise ValueError("Path escapes base directory")
    return target_resolved


def get_brain_sources() -> list[tuple[str, Path, Path]]:
    override = os.environ.get("TRAJECTORY_BRAIN_DIR", "").strip()
    if override:
        out: list[tuple[str, Path, Path]] = []
        for raw_part in override.split(os.pathsep):
            part = raw_part.strip()
            if not part:
                continue
            p = Path(part)
            src = "cli" if "antigravity-cli" in str(p).lower() else "app"
            out.append((src, p, p.parent))
        if out:
            return out

    sources: list[tuple[str, Path, Path]] = []
    seen: set[Path] = set()

    def _add(src: str, brain: Path, root: Path) -> None:
        try:
            key = brain.resolve(strict=False)
        except OSError:
            key = brain
        if key in seen:
            return
        seen.add(key)
        sources.append((src, brain, root))

    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if app_data:
        app_root = Path(app_data)
        src = "cli" if "antigravity-cli" in str(app_root).lower() else "app"
        _add(src, app_root / "brain", app_root)

    home = Path.home() / ".gemini"
    _add("app", home / "antigravity" / "brain", home / "antigravity")
    _add("cli", home / "antigravity-cli" / "brain", home / "antigravity-cli")
    return sources


def locate_conversation(conversation_id: str) -> tuple[str, Path, Path]:
    cid = validate_conversation_id(conversation_id)
    sources = get_brain_sources()
    fallback_dir: tuple[str, Path, Path] | None = None
    for src, brain, root in sources:
        conv_dir = brain / cid
        try:
            if _has_symlink_component(conv_dir, brain):
                continue
            _safe_resolve_under(conv_dir, brain)
            if not conv_dir.is_dir():
                continue
            if fallback_dir is None:
                fallback_dir = (src, brain, root)
            tp = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
            if not _has_symlink_component(tp, brain):
                resolved_tp = _safe_resolve_under(tp, brain)
                if resolved_tp.is_file():
                    return src, brain, root
        except (ValueError, OSError):
            continue
    return fallback_dir if fallback_dir is not None else sources[0]


def transcript_path_for(conversation_id: str, full: bool = False) -> Path:
    cid = validate_conversation_id(conversation_id)
    _, brain, _ = locate_conversation(cid)
    filename = "transcript_full.jsonl" if full else "transcript.jsonl"
    conv_dir = brain / cid
    candidate = conv_dir / ".system_generated" / "logs" / filename
    if _has_symlink_component(candidate, brain):
        raise ValueError("Symlink rejected")
    return _safe_resolve_under(candidate, brain)


def _collect_session_candidates(
    source_filter: str = "all",
) -> tuple[list[tuple[float, str, str, Path, Path]], list[str]]:
    candidates: list[tuple[float, str, str, Path, Path]] = []
    sources_available: list[str] = []
    seen_cids: set[str] = set()
    for src, brain, root in get_brain_sources():
        try:
            if not brain.is_dir():
                continue
            children = list(brain.iterdir())
        except OSError:
            continue
        has_any = False
        for child in children:
            try:
                if _has_symlink_component(child, brain) or not child.is_dir() or not UUID_DIR_RE.fullmatch(child.name):
                    continue
                _safe_resolve_under(child, brain)
                tp = child / ".system_generated" / "logs" / "transcript.jsonl"
                if _has_symlink_component(tp, brain):
                    continue
                resolved_tp = _safe_resolve_under(tp, brain)
                if not resolved_tp.is_file():
                    continue
                mtime = resolved_tp.stat().st_mtime
            except (ValueError, OSError):
                continue
            has_any = True
            if source_filter not in ("all", "") and src != source_filter:
                continue
            if child.name in seen_cids:
                continue
            seen_cids.add(child.name)
            candidates.append((mtime, child.name, src, resolved_tp, root))
        if has_any and src not in sources_available:
            sources_available.append(src)
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates, sources_available


def _unescape_pbtxt_string(raw: str) -> str:
    simple = {
        "a": b"\a",
        "b": b"\b",
        "f": b"\f",
        "n": b"\n",
        "r": b"\r",
        "t": b"\t",
        "v": b"\v",
        "\\": b"\\",
        '"': b'"',
        "'": b"'",
    }
    buf = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\" or i + 1 >= n:
            buf.extend(ch.encode("utf-8"))
            i += 1
            continue
        nxt = raw[i + 1]
        if nxt in simple:
            buf.extend(simple[nxt])
            i += 2
            continue
        if "0" <= nxt <= "7":
            j = i + 1
            end = min(n, i + 4)
            while j < end and "0" <= raw[j] <= "7":
                j += 1
            buf.append(int(raw[i + 1 : j], 8) & 0xFF)
            i = j
            continue
        if nxt in ("x", "X"):
            j = i + 2
            end = min(n, i + 4)
            while j < end and raw[j] in "0123456789abcdefABCDEF":
                j += 1
            if j > i + 2:
                buf.append(int(raw[i + 2 : j], 16) & 0xFF)
                i = j
                continue
        if nxt == "u" and i + 6 <= n and all(c in "0123456789abcdefABCDEF" for c in raw[i + 2 : i + 6]):
            buf.extend(chr(int(raw[i + 2 : i + 6], 16)).encode("utf-8", errors="replace"))
            i += 6
            continue
        if nxt == "U" and i + 10 <= n and all(c in "0123456789abcdefABCDEF" for c in raw[i + 2 : i + 10]):
            cp = int(raw[i + 2 : i + 10], 16)
            if 0 <= cp <= 0x10FFFF:
                buf.extend(chr(cp).encode("utf-8", errors="replace"))
                i += 10
                continue
        buf.extend(nxt.encode("utf-8"))
        i += 2
    return buf.decode("utf-8", errors="replace")


def read_annotation_title(conversation_id: str, root_dir: Path | None = None) -> str | None:
    cid = validate_conversation_id(conversation_id)
    roots = [root_dir] if root_dir is not None else [r for _, _, r in get_brain_sources()]
    for root in roots:
        ann_dir = root / "annotations"
        pbtxt = ann_dir / f"{cid}.pbtxt"
        try:
            if _has_symlink_component(pbtxt, root):
                continue
            resolved = _safe_resolve_under(pbtxt, root)
            if not resolved.is_file():
                continue
            if resolved.stat().st_size > _MAX_ANNOTATION_BYTES:
                continue
            raw = resolved.read_text(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue
        m = PBTXT_TITLE_RE.search(raw)
        if not m:
            continue
        val = _unescape_pbtxt_string(m.group(1))
        clean = val.strip()
        if clean:
            return clean
    return None


def validate_loopback_address(addr: str) -> str | None:
    raw = (addr or "").strip()
    if not raw or "://" in raw or any(ch in raw for ch in ("/", "@", "?", "#", " ", "\t", "\r", "\n")):
        return None
    try:
        parsed = urllib.parse.urlsplit(f"http://{raw}")
        port = parsed.port
    except ValueError:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.path or parsed.query or parsed.fragment:
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    host_fmt = f"[{host}]" if ":" in host else host
    return f"{host_fmt}:{port}" if port is not None else host_fmt


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise urllib.error.HTTPError(req.full_url, code, "Redirects blocked", headers, fp)


def fetch_service_titles(force: bool = False) -> dict[str, str]:
    addr_raw = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr_raw or not csrf:
        return {}
    safe_addr = validate_loopback_address(addr_raw)
    if not safe_addr:
        return {}
    cache_key = (safe_addr, csrf)
    now = time.monotonic()
    if (
        not force
        and _SERVICE_TITLES_CACHE["key"] == cache_key
        and (now - float(_SERVICE_TITLES_CACHE["ts"])) < _SERVICE_TITLES_TTL
    ):
        return dict(_SERVICE_TITLES_CACHE["data"])
    try:
        req = urllib.request.Request(
            f"http://{safe_addr}/product.v1.ConversationService/ListConversations",
            data=json.dumps({"pageSize": 100, "includeArchived": True}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": csrf,
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
        with opener.open(req, timeout=2) as resp:
            raw_body = resp.read(_MAX_SERVICE_RESPONSE_BYTES + 1)
            if len(raw_body) > _MAX_SERVICE_RESPONSE_BYTES:
                raise ValueError("Service response too large")
            data = json.loads(raw_body.decode("utf-8"))
        out: dict[str, str] = {}
        for conv in data.get("conversations") or []:
            if not isinstance(conv, dict):
                continue
            cid = conv.get("id")
            ann = conv.get("annotations") or {}
            st = conv.get("state") or {}
            t = (
                (ann.get("title") or st.get("summary") or "").strip()
                if isinstance(ann, dict) and isinstance(st, dict)
                else ""
            )
            if isinstance(cid, str) and cid and t:
                out[cid] = t
        _SERVICE_TITLES_CACHE["key"] = cache_key
        _SERVICE_TITLES_CACHE["ts"] = now
        _SERVICE_TITLES_CACHE["data"] = out
        return dict(out)
    except Exception:
        _SERVICE_TITLES_CACHE["key"] = cache_key
        _SERVICE_TITLES_CACHE["ts"] = now
        _SERVICE_TITLES_CACHE["data"] = {}
        return {}


def _safe_exists(path: Path) -> bool:
    try:
        return path.exists()
    except (OSError, ValueError):
        return False


def _path_to_file_uri(raw_path: str | None, check_exists: bool = True) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = raw_path.strip()
    if not p or any(ch in p for ch in ("\x00", "\r", "\n")):
        return None
    if p.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(p)
        if parsed.scheme.lower() != "file":
            return None
        if parsed.netloc.lower() not in ("", "localhost"):
            return None
        if parsed.query or parsed.fragment:
            return None
        decoded_path = urllib.parse.unquote(parsed.path)
        if (
            not decoded_path
            or decoded_path.startswith("//")
            or "\\" in decoded_path
            or any(ch in decoded_path for ch in ("\x00", "\r", "\n"))
            or ".." in PurePosixPath(decoded_path).parts
        ):
            return None
        if re.match(r"^/[A-Za-z]:/", decoded_path):
            local_str = decoded_path[1:]
            if check_exists and not _safe_exists(Path(local_str)):
                return None
            return "file:///" + urllib.parse.quote(local_str, safe="/:")
        if decoded_path.startswith("/"):
            if check_exists and not _safe_exists(Path(decoded_path)):
                return None
            return "file://" + urllib.parse.quote(decoded_path, safe="/:")
        return None
    if "://" in p or p.startswith("\\\\") or p.startswith("//"):
        return None
    norm = p.replace("\\", "/")
    if ".." in PurePosixPath(norm).parts:
        return None
    if re.match(r"^[A-Za-z]:/", norm):
        if check_exists and not _safe_exists(Path(p)):
            return None
        return "file:///" + urllib.parse.quote(norm, safe="/:")
    if norm.startswith("/"):
        if check_exists and not _safe_exists(Path(p)):
            return None
        return "file://" + urllib.parse.quote(norm, safe="/:")
    return None


def _extract_file_info(
    decoded_args: dict[str, Any], check_exists: bool = True
) -> tuple[str | None, str | None, str | None]:
    for key in FILE_ARG_KEYS:
        val = decoded_args.get(key)
        if isinstance(val, str) and val.strip():
            raw = val.strip()
            uri = _path_to_file_uri(raw, check_exists=check_exists)
            name = raw.replace("\\", "/").rstrip("/").split("/")[-1]
            return raw, name, uri
    return None, None, None
