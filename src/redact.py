from __future__ import annotations

from functools import lru_cache
import re

_PRIVATE_KEY_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_PRIVATE_KEY_END_RE = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_PEM_HEADER_RE = re.compile(r"(?:Proc-Type|DEK-Info|Version|Comment|Hash|Charset)[ \t]*:[^\r\n\"\\]+")
_PEM_B64_RE = re.compile(r"[A-Za-z0-9+/=]+")
_PEM_ELLIPSIS_RE = re.compile(r"(?:…|\.\.\.)[^\r\n\"\\]*")
_PEM_BLANK_TO_B64_RE = re.compile(r"(?:[ \t]*(?:\\\\r\\\\n|\\\\n|\\r\\n|\\n)|[ \t]*\r?\n)+[ \t]*[A-Za-z0-9+/=]{10,}")
_PREFIX_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9-])(?:"
    r"sk-proj-[A-Za-z0-9_-]{20,}|"
    r"sk-svcacct-[A-Za-z0-9_-]{20,}|"
    r"sk-ant-[A-Za-z0-9_-]{20,}|"
    r"sk-or-v1-[A-Za-z0-9]{20,}|"
    r"sk[_-](?:live|test)[_-][A-Za-z0-9]{16,}|"
    r"rk[_-](?:live|test)[_-][A-Za-z0-9]{16,}|"
    r"whsec_[A-Za-z0-9]{16,}|"
    r"sk-[A-Za-z0-9]{20,}|"
    r"gh[pousr]_[A-Za-z0-9]{24,}|"
    r"github_pat_[A-Za-z0-9_]{30,}|"
    r"glpat-[A-Za-z0-9_-]{20,}|"
    r"(?:AKIA|ASIA)[0-9A-Z]{16}|"
    r"AIza[0-9A-Za-z_-]{35}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|"
    r"npm_[A-Za-z0-9]{24,}|"
    r"pypi-[A-Za-z0-9_-]{24,}|"
    r"hf_[A-Za-z0-9]{24,}|"
    r"gsk_[A-Za-z0-9]{20,}|"
    r"SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}|"
    r"dop_v1_[a-f0-9]{32,}|"
    r"r8_[A-Za-z0-9]{20,}"
    r")(?![A-Za-z0-9-])"
)
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]{10,}\b|\.[A-Za-z0-9_-]*(?:…|\.\.\.)|(?:…|\.\.\.))"
)
_URL_CREDS_RE = re.compile(
    r"(?<![A-Za-z0-9+.-])([a-zA-Z][a-zA-Z0-9+.-]{0,24}://[^/\s:@]*:)([^/\s@]+)(@)"
)
_URL_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9+.-])(https?://)([^/\s:@]{8,})(@)",
    re.IGNORECASE,
)
_SAS_SIG_RE = re.compile(r"""(?i)([?&]sig=)(\[REDACTED\][^\s&"'`,}\]]*|[^\s&"'`,}\]]{8,})""")
_BEARER_RE = re.compile(r"""(?i)(\bbearer[ \t]+)(\[REDACTED\][^\s"'`,;<>\\}\]]*|[^\s"'`,;<>\\}\]]{12,})""")
_BEARER_PROSE_WORDS = frozenset(
    {
        "authentication",
        "authorization",
        "credentials",
        "configuration",
        "implementation",
        "specification",
        "verification",
        "placeholder",
    }
)
_ASSIGN_KEY_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])([A-Za-z][A-Za-z0-9_-]{1,63})(?![A-Za-z0-9_-])((?:\\["']|["'])?[ \t]*[:=][ \t]*)"""
)
_AUTH_MULTI_PREFIX_RE = re.compile(
    r"(?i)(?:aws4-hmac-sha256|digest|hawk|oauth|hoba|mutual|vapid)[ \t]+([^\r\n]{8,})"
)
_AUTH_SCHEME_PREFIX_RE = re.compile(
    r"""(?i)((?:bearer|basic|token|api[-_]?key|key|bot|ssws|oauth|session|hmac|pat|jwt|negotiate|ntlm)[ \t]+)(["']?)(\[REDACTED\][^\s"'`,;<>\\}\]]*|[^\s"'`,;<>\\}\]]{8,})"""
)
_AUTH_RAW_VAL_RE = re.compile(r"""(\[REDACTED\][A-Za-z0-9._~+/=:$!*@^%-]*|[A-Za-z0-9._~+/=:$!*@^%-]{12,})""")
_AUTH_QUOTED_SCHEME_RE = re.compile(
    r"(?i)^(?:bearer|basic|token|api[-_]?key|key|bot|ssws|oauth|session|hmac|pat|jwt|negotiate|ntlm|aws4-hmac-sha256|digest|hawk|hoba|mutual|vapid)[ \t]+(.*)$"
)
_UNQUOTED_VAL_RE = re.compile(r"""((?:\[REDACTED\]|[^\s"'`,}&\[\]\\]|\[(?!REDACTED\]))+)""")
_UNQUOTED_LINE_RE = re.compile(r"([^\r\n]+)")
_COOKIE_EQ_VAL_RE = re.compile(
    r"""((?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"'`,;}\\]+)(?:[ \t]*;[ \t]*[A-Za-z0-9_.-]+(?:=(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"'`,;}\\]*))?)*)"""
)
_CODE_EXPR_RE = re.compile(
    r"^(?:[A-Za-z_][A-Za-z0-9_.]*\(|![A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_.]*|\[(?:\.\.\.|\]))"
)
_NESTED_ASSIGN_PREFIX_RE = re.compile(r"[(,{;][A-Za-z_][A-Za-z0-9_.-]{0,63}[=:]$")
_NESTED_KEY_SUFFIX_RE = re.compile(r"[(,{;][A-Za-z_][A-Za-z0-9_.-]{0,63}$")
_DOTTED_ASSIGN_PREFIX_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]{0,31}\.){1,6}([A-Za-z_][A-Za-z0-9_-]{1,63})[=:]$")
_DOTTED_KEY_SUFFIX_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]{0,31}\.){1,6}([A-Za-z_][A-Za-z0-9_-]{1,63})$")
_NESTED_QUOTED_TAIL_RE = re.compile(r"""[ \t]*[=:][ \t]*(?:\\["']|["'])""")
_STRICT_CRED_KEY_RE = re.compile(r"(?:^|_)(?:passwords?|passwds?|passphrases?|secrets?|api_?keys?|private_?keys?)(?:_|$)")
_SENSITIVE_KEY_RE = re.compile(
    r"(?:^|_)(?:"
    r"api_?keys?|"
    r"secrets?|"
    r"access_?keys?|"
    r"private_?keys?|"
    r"signing_?keys?|"
    r"encryption_?keys?|"
    r"master_?keys?|"
    r"passwords?|"
    r"passwds?|"
    r"passphrases?|"
    r"tokens?|"
    r"cookies?|"
    r"authorizations?|"
    r"credentials?|"
    r"session_?ids?|"
    r"connection_?strings?|"
    r"x_amz_signature"
    r")(?:_|$)|api_?keys?(?:_|$)"
)
_NON_SECRET_SUFFIXES = (
    "_re",
    "_regex",
    "_pattern",
    "_count",
    "_len",
    "_length",
    "_enabled",
    "_disabled",
    "_flag",
    "_mode",
    "_summary",
    "_metric",
    "_metrics",
    "_label",
    "_title",
    "_hint",
    "_placeholder",
    "_pct",
    "_percent",
    "_rate",
    "_ratio",
    "_limit",
    "_max",
    "_min",
)
_NON_SECRET_KEYS = frozenset(
    {
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "total_tokens",
        "context_tokens",
        "context_peak_tokens",
        "context_current_tokens",
        "token_summary",
        "prompt_tokens",
        "completion_tokens",
        "cached_tokens",
        "reasoning_tokens",
        "max_tokens",
        "token_count",
        "tokens_used",
        "mask_secrets",
        "show_tokens",
        "query_tokens",
        "prev_tokens",
        "pre_tokens",
        "active_tokens",
        "selected_session_id",
        "pending_session_id",
    }
)
_TOKEN_METRIC_KEYS = frozenset(
    {
        "input",
        "cache",
        "output",
        "tok_per_s",
        "total",
        "input_tokens",
        "cache_read_tokens",
        "output_tokens",
        "total_tokens",
    }
)
_CAMEL_ACRONYM_RE = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_SAFE_SENTINELS = frozenset({"true", "false", "none", "null", "undefined"})
_SAFE_URL_USERS = frozenset({"anonymous", "username", "yourusername"})


_SENTINEL_ONLY_RE = re.compile(r"\[REDACTED\](?:…|\.\.\.)?")


def _is_sentinel(val: str, min_len: int = 8) -> bool:
    s = val.strip()
    return len(s) < min_len or bool(_SENTINEL_ONLY_RE.fullmatch(s)) or s.lower() in _SAFE_SENTINELS


def _is_dict_sentinel_str(val: str) -> bool:
    s = val.strip()
    return not s or bool(_SENTINEL_ONLY_RE.fullmatch(s)) or s.lower() in _SAFE_SENTINELS


def _is_auth_sentinel(val: str, min_len: int = 8) -> bool:
    s = val.strip()
    if _is_sentinel(s, min_len=min_len):
        return True
    m = _AUTH_QUOTED_SCHEME_RE.match(s)
    if m:
        return _is_sentinel(m.group(1), min_len=min_len)
    return False


@lru_cache(maxsize=2048)
def _is_sensitive_key(key: str) -> bool:
    normalized = _CAMEL_RE.sub(r"\1_\2", _CAMEL_ACRONYM_RE.sub(r"\1_\2", key)).replace("-", "_").lower()
    if normalized in _NON_SECRET_KEYS or normalized.endswith(_NON_SECRET_SUFFIXES):
        return False
    return bool(_SENSITIVE_KEY_RE.search(normalized))


def _redact_private_keys(text: str) -> tuple[str, int]:
    out_parts: list[str] = []
    last_emit = 0
    search_pos = 0
    count = 0
    n = len(text)
    next_end: re.Match[str] | None = None
    no_more_ends = False
    cached_next_begin: re.Match[str] | None = None
    no_more_begins = False

    while search_pos < n:
        if cached_next_begin is not None and cached_next_begin.start() >= search_pos:
            m = cached_next_begin
            cached_next_begin = None
        elif no_more_begins:
            break
        else:
            m = _PRIVATE_KEY_BEGIN_RE.search(text, search_pos)
            if not m:
                break

        pos = m.end()

        if not no_more_ends and (next_end is None or next_end.start() < pos):
            next_end = _PRIVATE_KEY_END_RE.search(text, pos)
            if next_end is None:
                no_more_ends = True

        if next_end is not None:
            if not no_more_begins and (cached_next_begin is None or cached_next_begin.start() < pos):
                cached_next_begin = _PRIVATE_KEY_BEGIN_RE.search(text, pos)
                if cached_next_begin is None:
                    no_more_begins = True
            if cached_next_begin is None or next_end.start() < cached_next_begin.start():
                out_parts.append(text[last_emit : m.start()])
                out_parts.append("[REDACTED]")
                count += 1
                last_emit = next_end.end()
                search_pos = next_end.end()
                next_end = None
                continue

        while pos < n:
            before_sep = pos
            while pos < n and text[pos] in " \t":
                pos += 1
            had_newline = False
            for sep in ("\\\\r\\\\n", "\\\\n", "\\r\\n", "\\n", "\r\n", "\n"):
                if text.startswith(sep, pos):
                    pos += len(sep)
                    had_newline = True
                    break

            if pos == before_sep:
                break

            scan_pos = pos
            if had_newline:
                while scan_pos < n and text[scan_pos] in " \t":
                    scan_pos += 1

            mh = _PEM_HEADER_RE.match(text, scan_pos)
            if mh:
                pos = mh.end()
                continue

            me = _PEM_ELLIPSIS_RE.match(text, scan_pos)
            if me:
                pos = me.end()
                break

            mb = _PEM_B64_RE.match(text, scan_pos)
            if mb:
                chunk_end = mb.end()
                chunk_len = chunk_end - scan_pos
                after = text[chunk_end : chunk_end + 3]
                has_ell = after.startswith("…") or after.startswith("...")
                if chunk_len >= 10:
                    pos = chunk_end + (1 if after.startswith("…") else 3 if after.startswith("...") else 0)
                    continue
                if chunk_len >= 3 and has_ell:
                    pos = chunk_end + (1 if after.startswith("…") else 3)
                    break
                if chunk_len >= 4:
                    tail_pos = chunk_end
                    while tail_pos < n and text[tail_pos] in " \t":
                        tail_pos += 1
                    if tail_pos == n or text[tail_pos] == '"' or text.startswith('\\"', tail_pos):
                        pos = chunk_end
                        break

            if had_newline:
                mb2 = _PEM_BLANK_TO_B64_RE.match(text, pos)
                if mb2:
                    chunk_end = mb2.end()
                    after = text[chunk_end : chunk_end + 3]
                    pos = chunk_end + (1 if after.startswith("…") else 3 if after.startswith("...") else 0)
                    continue

            pos = before_sep
            break

        out_parts.append(text[last_emit : m.start()])
        out_parts.append("[REDACTED]")
        count += 1
        last_emit = pos
        search_pos = pos

    if not count:
        return text, 0
    out_parts.append(text[last_emit:])
    return "".join(out_parts), count


def _find_bounded_closing_quote(text: str, start: int, quote: str, max_span: int = 2048) -> int:
    end = min(len(text), start + max_span)
    i = start
    while i < end:
        ch = text[i]
        if ch == "\\" and i + 1 < end:
            i += 2
            continue
        if ch == quote:
            return i
        if ch == "…" or text.startswith("\n\n", i) or text.startswith("\r\n\r\n", i):
            return -1
        i += 1
    return -1


def _scan_quoted(text: str, start: int, quote: str) -> tuple[str, int, bool]:
    n = len(text)
    i = start + 1
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] not in "\r\n":
            i += 2
            continue
        if ch == quote:
            return text[start + 1 : i], i + 1, True
        if ch in "\r\n":
            close_idx = _find_bounded_closing_quote(text, i + 1, quote)
            if close_idx != -1:
                return text[start + 1 : close_idx], close_idx + 1, True
            return text[start + 1 : i], i, False
        i += 1
    return text[start + 1 : n], n, False


def _scan_escaped_double_quoted(text: str, start: int) -> tuple[str, int, bool]:
    n = len(text)
    i = start + 2
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == '"':
                return text[start + 2 : i], i + 2, True
            if nxt in "\r\n":
                return text[start + 2 : i], i, False
            i += 2
            continue
        if ch in '"\r\n':
            return text[start + 2 : i], i, False
        i += 1
    return text[start + 2 : n], n, False


def _redact_assignments(text: str) -> tuple[str, int]:
    out_parts: list[str] = []
    last_emit = 0
    search_pos = 0
    count = 0
    n = len(text)

    while search_pos < n:
        m = _ASSIGN_KEY_RE.search(text, search_pos)
        if not m:
            break
        key = m.group(1)
        if not _is_sensitive_key(key):
            search_pos = m.end()
            continue

        val_start = m.end()
        if val_start >= n:
            break

        key_low = key.lower()
        sep = m.group(2)
        is_auth = key_low.endswith("authorization") or key_low.endswith("authorizations")
        is_cookie = key_low in ("cookie", "cookies", "set-cookie", "set-cookies")

        if text.startswith('\\"', val_start):
            val, next_pos, closed = _scan_escaped_double_quoted(text, val_start)
            is_label_echo = key_low in ("tokens", "secrets", "cookies", "authorizations") and val.strip().lower() == key_low
            sentinel = is_label_echo or (_is_auth_sentinel(val, min_len=6) if is_auth else _is_sentinel(val, min_len=6))
            if not sentinel:
                out_parts.append(text[last_emit:val_start])
                out_parts.append('\\"[REDACTED]\\"' if closed else '\\"[REDACTED]')
                count += 1
                last_emit = next_pos
            search_pos = next_pos
            continue

        ch = text[val_start]
        if ch in ('"', "'"):
            val, next_pos, closed = _scan_quoted(text, val_start, ch)
            is_label_echo = key_low in ("tokens", "secrets", "cookies", "authorizations") and val.strip().lower() == key_low
            sentinel = is_label_echo or (_is_auth_sentinel(val, min_len=6) if is_auth else _is_sentinel(val, min_len=6))
            if not sentinel:
                out_parts.append(text[last_emit:val_start])
                out_parts.append(f"{ch}[REDACTED]{ch}" if closed else f"{ch}[REDACTED]")
                count += 1
                last_emit = next_pos
            search_pos = next_pos
            continue

        if is_auth:
            mm = _AUTH_MULTI_PREFIX_RE.match(text, val_start)
            if mm and not _is_sentinel(mm.group(1)):
                out_parts.append(text[last_emit:val_start])
                out_parts.append("[REDACTED]")
                count += 1
                last_emit = mm.end()
                search_pos = mm.end()
                continue
            ms = _AUTH_SCHEME_PREFIX_RE.match(text, val_start)
            if ms and not _is_sentinel(ms.group(3)):
                out_parts.append(text[last_emit:val_start])
                out_parts.append(f"{ms.group(1)}{ms.group(2)}[REDACTED]")
                count += 1
                last_emit = ms.end()
                search_pos = ms.end()
                continue
            mr = _AUTH_RAW_VAL_RE.match(text, val_start)
            if mr and not _is_sentinel(mr.group(1)):
                out_parts.append(text[last_emit:val_start])
                out_parts.append("[REDACTED]")
                count += 1
                last_emit = mr.end()
                search_pos = mr.end()
                continue
            search_pos = val_start
            continue

        if is_cookie:
            if ":" in sep:
                ml = _UNQUOTED_LINE_RE.match(text, val_start)
                if ml and not _is_sentinel(ml.group(1)):
                    out_parts.append(text[last_emit:val_start])
                    out_parts.append("[REDACTED]")
                    count += 1
                    last_emit = ml.end()
                    search_pos = ml.end()
                    continue
            else:
                mc = _COOKIE_EQ_VAL_RE.match(text, val_start)
                if mc and not _is_sentinel(mc.group(1)):
                    out_parts.append(text[last_emit:val_start])
                    out_parts.append("[REDACTED]")
                    count += 1
                    last_emit = mc.end()
                    search_pos = mc.end()
                    continue
            search_pos = val_start
            continue

        mu = _UNQUOTED_VAL_RE.match(text, val_start)
        if mu:
            cand = mu.group(1)
            stripped_cand = cand.rstrip(",);")
            norm_key = _CAMEL_RE.sub(r"\1_\2", _CAMEL_ACRONYM_RE.sub(r"\1_\2", key)).replace("-", "_").lower()
            is_strict_cred = bool(_STRICT_CRED_KEY_RE.search(norm_key))
            min_unquoted = 6 if is_strict_cred else 8
            is_code_expr = (not is_strict_cred) and bool(_CODE_EXPR_RE.match(cand))
            end_pos = mu.end()
            next_is_quote = end_pos < n and (
                text[end_pos] in ('"', "'")
                or text.startswith('\\"', end_pos)
                or text.startswith("\\'", end_pos)
            )
            has_nested_assign = (next_is_quote and bool(_NESTED_ASSIGN_PREFIX_RE.search(cand))) or (
                bool(_NESTED_KEY_SUFFIX_RE.search(cand)) and bool(_NESTED_QUOTED_TAIL_RE.match(text, end_pos))
            )
            if not has_nested_assign:
                m_dot = _DOTTED_ASSIGN_PREFIX_RE.match(cand) if next_is_quote else None
                if m_dot and _is_sensitive_key(m_dot.group(1)):
                    has_nested_assign = True
                elif not next_is_quote:
                    m_dot_k = _DOTTED_KEY_SUFFIX_RE.match(cand)
                    if m_dot_k and _is_sensitive_key(m_dot_k.group(1)) and _NESTED_QUOTED_TAIL_RE.match(text, end_pos):
                        has_nested_assign = True
            if (
                not _is_sentinel(cand, min_len=min_unquoted)
                and stripped_cand != key
                and not is_code_expr
                and not has_nested_assign
            ):
                out_parts.append(text[last_emit:val_start])
                out_parts.append("[REDACTED]")
                count += 1
                last_emit = mu.end()
                search_pos = mu.end()
                continue

        search_pos = val_start

    if not count:
        return text, 0
    out_parts.append(text[last_emit:])
    return "".join(out_parts), count


def redact_secrets(text: str | None) -> tuple[str, int]:
    if not text:
        return "", 0
    count = 0

    def _replace_whole(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "[REDACTED]"

    def _replace_url(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}[REDACTED]{match.group(3)}"

    def _replace_url_token(match: re.Match[str]) -> str:
        nonlocal count
        val = match.group(2)
        if _is_sentinel(val) or val.lower() in _SAFE_URL_USERS:
            return match.group(0)
        count += 1
        return f"{match.group(1)}[REDACTED]{match.group(3)}"

    def _replace_group2(match: re.Match[str]) -> str:
        nonlocal count
        val = match.group(2)
        if _is_sentinel(val):
            return match.group(0)
        count += 1
        return f"{match.group(1)}[REDACTED]"

    def _replace_bearer(match: re.Match[str]) -> str:
        nonlocal count
        val = match.group(2)
        if _is_sentinel(val) or val.lower() in _BEARER_PROSE_WORDS:
            return match.group(0)
        count += 1
        return f"{match.group(1)}[REDACTED]"

    out = text
    if "-----BEGIN " in out:
        out, c_pem = _redact_private_keys(out)
        count += c_pem
    out = _PREFIX_TOKEN_RE.sub(_replace_whole, out)
    if "eyJ" in out:
        out = _JWT_RE.sub(_replace_whole, out)
    if "://" in out:
        out = _URL_CREDS_RE.sub(_replace_url, out)
        out = _URL_TOKEN_RE.sub(_replace_url_token, out)
    if "=" in out:
        out = _SAS_SIG_RE.sub(_replace_group2, out)
    if ":" in out or "=" in out:
        out, c_assign = _redact_assignments(out)
        count += c_assign
    if "bearer" in out.lower():
        out = _BEARER_RE.sub(_replace_bearer, out)
    return out, count


def redact_value(value: object, parent_sensitive: bool = False) -> tuple[object, int]:
    if isinstance(value, str):
        if parent_sensitive and not _is_dict_sentinel_str(value):
            return "[REDACTED]", 1
        return redact_secrets(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if parent_sensitive:
            return "[REDACTED]", 1
        return value, 0
    if isinstance(value, list):
        total = 0
        out_list = []
        for item in value:
            clean, c = redact_value(item, parent_sensitive=parent_sensitive)
            total += c
            out_list.append(clean)
        return out_list, total
    if isinstance(value, dict):
        total = 0
        out_dict = {}
        for k, v in value.items():
            key_sensitive = parent_sensitive
            if not key_sensitive and isinstance(k, str) and _is_sensitive_key(k):
                if not (
                    k.lower() == "tokens"
                    and isinstance(v, dict)
                    and v
                    and set(v.keys()).issubset(_TOKEN_METRIC_KEYS)
                ):
                    key_sensitive = True
            clean, c = redact_value(v, parent_sensitive=key_sensitive)
            total += c
            out_dict[k] = clean
        return out_dict, total
    return value, 0
