function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDur(s) {
  if (s === null || s === undefined) return "";
  const n = Number(s);
  if (!Number.isFinite(n)) return "";
  if (n < 0.9995) return `${Math.round(n * 1000)}ms`;
  if (n < 59.95) return `${n.toFixed(1)}s`;
  const totalSec = Math.round(n);
  if (totalSec >= 3600) {
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    return `${h}h${String(m).padStart(2, "0")}m`;
  }
  const m = Math.floor(totalSec / 60);
  const r = totalSec % 60;
  return `${m}m${String(r).padStart(2, "0")}s`;
}

function fmtAxisTick(sec, step = 60) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n <= 0.0005) return "0s";
  if (step < 1) {
    if (n < 0.9995) return `+${Math.round(n * 1000)}ms`;
    const totalTenths = Math.round(n * 10);
    const totalSec = Math.floor(totalTenths / 10);
    const tenths = totalTenths % 10;
    if (totalSec < 60) return `+${totalSec}.${tenths}s`;
    if (totalSec < 3600) {
      const m = Math.floor(totalSec / 60);
      const s = totalSec % 60;
      return `+${m}m${String(s).padStart(2, "0")}.${tenths}s`;
    }
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    return `+${h}h${String(m).padStart(2, "0")}m${String(s).padStart(2, "0")}.${tenths}s`;
  }
  if (step < 60) {
    const totalSec = Math.round(n);
    if (totalSec >= 3600) {
      const h = Math.floor(totalSec / 3600);
      const m = Math.floor((totalSec % 3600) / 60);
      const s = totalSec % 60;
      return `+${h}h${String(m).padStart(2, "0")}m${String(s).padStart(2, "0")}s`;
    }
    return `+${fmtDur(totalSec)}`;
  }
  return `+${fmtDur(n)}`;
}

function fmtTokens(n) {
  const v = Number(n || 0);
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}k`;
  return String(v);
}

function fmtRelativeAge(seconds, dayUnit = "d") {
  const n = Number(seconds);
  if (!Number.isFinite(n)) return "";
  const s = Math.max(0, Math.floor(n));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}${dayUnit || "d"}`;
}

function classifyCacheFreshness(lastModelTs, nowMs, compactedPending = false) {
  const now = nowMs === undefined ? Date.now() : nowMs;
  const tsNum = Number(lastModelTs);
  const hasTs = lastModelTs !== null && lastModelTs !== undefined && Number.isFinite(tsNum) && tsNum > 0;
  const ageSec = hasTs ? Math.max(0, Math.floor(now / 1000 - tsNum)) : null;
  if (compactedPending) {
    return { state: "compacted", ageSec };
  }
  if (!hasTs) return null;
  if (ageSec < 180) return { state: "warm", ageSec };
  if (ageSec < 1800) return { state: "uncertain", ageSec };
  return { state: "cold", ageSec };
}

function fmtClockTime(createdAt, startTs) {
  let d = null;
  if (createdAt) {
    const parsed = new Date(createdAt);
    if (!Number.isNaN(parsed.getTime())) d = parsed;
  }
  if (!d && startTs !== null && startTs !== undefined && Number.isFinite(Number(startTs))) {
    const parsed = new Date(Number(startTs) * 1000);
    if (!Number.isNaN(parsed.getTime())) d = parsed;
  }
  if (!d) return "";
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function isSafeLocalFileUri(uri) {
  if (!uri || typeof uri !== "string" || uri.includes("\u0000") || uri.includes("\\") || uri.includes("\r") || uri.includes("\n")) return false;
  if (/(?:^|\/)(?:\.|%2e){2}(?:\/|$)/i.test(uri)) return false;
  try {
    const u = new URL(uri);
    if (u.protocol !== "file:") return false;
    if (u.search || u.hash) return false;
    const host = (u.hostname || "").toLowerCase();
    if (host !== "" && host !== "localhost") return false;
    const decoded = decodeURIComponent(u.pathname);
    if (!decoded || decoded.includes("\u0000") || decoded.includes("\\") || decoded.includes("\r") || decoded.includes("\n") || decoded.startsWith("//")) return false;
    if (decoded.split("/").includes("..")) return false;
    return true;
  } catch {
    return false;
  }
}

function formatSubtoolSummary(row) {
  if (row.child_steps !== undefined && row.child_steps !== null) {
    let txt = `${row.child_steps} ${t("steps")}`;
    if (row.child_errors > 0) {
      txt += ` · ${row.child_errors === 1 ? t("errorsOne") : t("errorsMany", { n: row.child_errors })}`;
    }
    return txt;
  }
  return row.result_preview || "";
}

function formatSpanLabel(sp) {
  if (sp.label_kind === "user") {
    return `${t("turnWord")} ${sp.turn} · ${sp.label_detail || t("untitled")}`;
  }
  if (sp.label_kind === "assistant") {
    const parts = [`${t("badgeAssistant")} · ${sp.output_tokens || 0} tok`];
    if (sp.raw_duration_s !== null && sp.raw_duration_s !== undefined) parts.push(fmtDur(sp.raw_duration_s));
    if (sp.tok_per_s) parts.push(`${sp.tok_per_s} tok/s`);
    return parts.join(" · ");
  }
  if (sp.label_kind === "subtool") {
    let txt = `${t("badgeSubtool")} · ${sp.tool_name || "subagent"} (${sp.child_steps || 0} ${t("steps")})`;
    if (sp.is_error) txt += ` · ${t("failedTag")}`;
    return txt;
  }
  if (sp.label_kind === "tool") {
    let txt = `${t("badgeTool")} · ${sp.tool_name || "tool"}`;
    if (sp.raw_duration_s !== null && sp.raw_duration_s !== undefined) txt += ` (${fmtDur(sp.raw_duration_s)})`;
    if (sp.is_error) txt += ` · ${t("failedTag")}`;
    return txt;
  }
  if (sp.label_kind === "checkpoint") {
    return `${t("badgeCompacted")} · ${sp.label_detail || t("contextCompacted")}`;
  }
  if (sp.label_kind === "context") {
    return `${t("badgeContext")} · ${sp.label_detail || t("systemMessage")}`;
  }
  if (sp.label_kind === "error") {
    return `${t("badgeError")} · ${sp.label_detail || ""}`;
  }
  return sp.label || "";
}

function highlight(text, q) {
  const raw = String(text ?? "");
  const terms = (Array.isArray(q) ? q : q ? [q] : [])
    .map((s) => String(s || ""))
    .filter(Boolean);
  if (!terms.length) return esc(raw);
  const sorted = [...new Set(terms)].sort((a, b) => b.length - a.length);
  const pattern = sorted.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const re = new RegExp(pattern, "gi");
  let out = "";
  let last = 0;
  for (const m of raw.matchAll(re)) {
    const start = m.index ?? 0;
    if (start > last) out += esc(raw.slice(last, start));
    out += `<mark class="hl">${esc(m[0])}</mark>`;
    last = start + m[0].length;
  }
  if (last < raw.length) out += esc(raw.slice(last));
  return out;
}

function formatJsonHighlighted(obj, filterQuery = "") {
  const raw = JSON.stringify(obj ?? {}, null, 2);
  const lines = raw.split("\n");
  const q = String(filterQuery || "").trim().toLowerCase();

  const colorizeLine = (ln) => {
    const tokenRe = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false)\b|\b(null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
    let out = "";
    let last = 0;
    for (const m of ln.matchAll(tokenRe)) {
      const start = m.index ?? 0;
      if (start > last) out += esc(ln.slice(last, start));
      if (m[1] !== undefined) {
        if (m[2]) {
          out += `<span class="json-k">${highlight(m[1], q)}</span>${esc(m[2])}`;
        } else {
          out += `<span class="json-s">${highlight(m[1], q)}</span>`;
        }
      } else if (m[3] !== undefined) {
        out += `<span class="json-b">${highlight(m[3], q)}</span>`;
      } else if (m[4] !== undefined) {
        out += `<span class="json-z">${highlight(m[4], q)}</span>`;
      } else if (m[5] !== undefined) {
        out += `<span class="json-n">${highlight(m[5], q)}</span>`;
      }
      last = start + m[0].length;
    }
    if (last < ln.length) out += esc(ln.slice(last));
    return out;
  };

  if (!q) {
    return {
      html: lines.map((ln) => colorizeLine(ln)).join("\n"),
      matchCount: lines.length,
      totalLines: lines.length,
    };
  }
  const matched = [];
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].toLowerCase().includes(q)) {
      matched.push(`<span class="json-z">${String(i + 1).padStart(3, " ")} </span>${colorizeLine(lines[i])}`);
    }
  }
  return {
    html: matched.join("\n"),
    matchCount: matched.length,
    totalLines: lines.length,
  };
}

function renderInlineMd(raw) {
  const tokens = [];
  let src = String(raw || "").replace(/\u0000/g, "");
  src = src.replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = tokens.length;
    tokens.push(`<code>${esc(code)}</code>`);
    return `\u0000${idx}\u0000`;
  });
  src = src.replace(/\[([^\]\n]+)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)/g, (full, label, href) => {
    if (!href) return full;
    const idx = tokens.length;
    try {
      const u = new URL(href);
      if (u.protocol === "http:" || u.protocol === "https:" || u.protocol === "mailto:") {
        tokens.push(`<span class="md-link" role="link" tabindex="0" data-ext-url="${esc(u.href)}">${esc(label)}</span>`);
        return `\u0000${idx}\u0000`;
      }
    } catch {
    }
    tokens.push(esc(label));
    return `\u0000${idx}\u0000`;
  });
  let html = esc(src);
  html = html.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
  html = html.replace(/\u0000(\d+)\u0000/g, (_, idx) => tokens[Number(idx)] || "");
  html = html.replace(/\u0000(\d+)\u0000/g, (_, idx) => tokens[Number(idx)] || "");
  return html;
}

function renderSafeMarkdown(raw) {
  const text = String(raw || "").replace(/\r\n/g, "\n");
  const lines = text.split("\n");
  const out = [];
  let inUl = false;
  let inOl = false;
  let fenceChar = "";
  let fenceLen = 0;
  let codeBuf = [];

  const closeLists = () => {
    if (inUl) {
      out.push("</ul>");
      inUl = false;
    }
    if (inOl) {
      out.push("</ol>");
      inOl = false;
    }
  };

  for (const ln of lines) {
    if (fenceChar) {
      const closeRe = fenceChar === "`" ? /^ {0,3}(`{3,})\s*$/ : /^ {0,3}(~{3,})\s*$/;
      const cm = ln.match(closeRe);
      if (cm && cm[1].length >= fenceLen) {
        out.push(`<pre class="md-code"><code>${esc(codeBuf.join("\n"))}</code></pre>`);
        fenceChar = "";
        fenceLen = 0;
        codeBuf = [];
      } else {
        codeBuf.push(ln);
      }
      continue;
    }
    const openM = ln.match(/^ {0,3}(`{3,}|~{3,})([^`\n]*)$/);
    if (openM && !(openM[1][0] === "`" && openM[2].includes("`"))) {
      closeLists();
      fenceChar = openM[1][0];
      fenceLen = openM[1].length;
      codeBuf = [];
      continue;
    }
    const trimmed = ln.trim();
    if (!trimmed) {
      closeLists();
      continue;
    }
    const h = trimmed.match(/^(#{1,6})\s+(.+)$/);
    if (h) {
      closeLists();
      const lvl = h[1].length;
      out.push(`<h${lvl}>${renderInlineMd(h[2])}</h${lvl}>`);
      continue;
    }
    if (/^[-*_]{3,}$/.test(trimmed)) {
      closeLists();
      out.push("<hr />");
      continue;
    }
    const bq = trimmed.match(/^>\s?(.*)$/);
    if (bq) {
      closeLists();
      out.push(`<blockquote>${renderInlineMd(bq[1])}</blockquote>`);
      continue;
    }
    const ul = trimmed.match(/^[-*+]\s+(.+)$/);
    if (ul) {
      if (inOl) {
        out.push("</ol>");
        inOl = false;
      }
      if (!inUl) {
        out.push("<ul>");
        inUl = true;
      }
      out.push(`<li>${renderInlineMd(ul[1])}</li>`);
      continue;
    }
    const ol = trimmed.match(/^\d+\.\s+(.+)$/);
    if (ol) {
      if (inUl) {
        out.push("</ul>");
        inUl = false;
      }
      if (!inOl) {
        out.push("<ol>");
        inOl = true;
      }
      out.push(`<li>${renderInlineMd(ol[1])}</li>`);
      continue;
    }
    closeLists();
    out.push(`<p>${renderInlineMd(trimmed)}</p>`);
  }
  if (fenceChar) {
    out.push(`<pre class="md-code"><code>${esc(codeBuf.join("\n"))}</code></pre>`);
  }
  closeLists();
  return `<div class="md-view">${out.join("")}</div>`;
}
