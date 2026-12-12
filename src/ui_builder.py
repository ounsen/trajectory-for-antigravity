from __future__ import annotations

import re
import secrets
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "ui"
UI_JS_DIR = UI_DIR / "js"
VENDOR_BUNDLE = ROOT_DIR / "vendor" / "ext-apps.bundle.js"
JS_MODULES: tuple[str, ...] = (
    "i18n.js",
    "state.js",
    "format.js",
    "query.js",
    "timeline.js",
    "render.js",
    "app.js",
)
EXPORT_RE = re.compile(r"export\s*\{([^}]+)\}\s*;?\s*$")
PLACEHOLDER_RE = re.compile(r"\{\{(CSP_NONCE|STYLES|EXT_APPS_SDK|APP_SCRIPT)\}\}")
CLOSE_SCRIPT_RE = re.compile(r"</(script)", re.IGNORECASE)
CLOSE_STYLE_RE = re.compile(r"</(style)", re.IGNORECASE)


def _escape_inline_script(source: str) -> str:
    return CLOSE_SCRIPT_RE.sub(r"<\\/\1", source)


def _escape_inline_style(source: str) -> str:
    return CLOSE_STYLE_RE.sub(r"<\\/\1", source)


def _inline_sdk_source() -> str:
    raw = VENDOR_BUNDLE.read_text(encoding="utf-8")
    m = EXPORT_RE.search(raw)
    if not m:
        return raw
    mappings: list[str] = []
    for item in m.group(1).split(","):
        part = item.strip()
        if not part:
            continue
        if " as " in part:
            internal, external = [p.strip() for p in part.split(" as ", 1)]
            mappings.append(f"{external}:{internal}")
        else:
            mappings.append(f"{part}:{part}")
    prefix = raw[: m.start()]
    return f"{prefix}\nconst __EXT_APPS={{{','.join(mappings)}}};"


def load_app_script() -> str:
    parts = [(UI_JS_DIR / name).read_text(encoding="utf-8") for name in JS_MODULES]
    return "\n\n".join(parts)


def build_app_html() -> str:
    template = (UI_DIR / "template.html").read_text(encoding="utf-8")
    styles = _escape_inline_style((UI_DIR / "styles.css").read_text(encoding="utf-8"))
    app_js = _escape_inline_script(load_app_script())
    sdk_js = _escape_inline_script(_inline_sdk_source())
    nonce = secrets.token_urlsafe(16)
    replacements = {
        "CSP_NONCE": nonce,
        "STYLES": styles,
        "EXT_APPS_SDK": sdk_js,
        "APP_SCRIPT": app_js,
    }
    return PLACEHOLDER_RE.sub(lambda m: replacements[m.group(1)], template)
