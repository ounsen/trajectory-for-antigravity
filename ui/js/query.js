const QUERY_FIELDS = new Set([
  "kind",
  "type",
  "tool",
  "status",
  "turn",
  "step",
  "ms",
  "exit",
  "code",
  "args",
  "result",
  "error",
  "text",
]);

function tokenizeQueryString(input) {
  const s = String(input || "");
  const out = [];
  let i = 0;
  const n = s.length;
  while (i < n) {
    while (i < n && /\s/.test(s[i])) i += 1;
    if (i >= n) break;
    let tok = "";
    let quote = null;
    while (i < n) {
      const ch = s[i];
      if (quote) {
        if (ch === "\\" && i + 1 < n) {
          tok += ch + s[i + 1];
          i += 2;
          continue;
        }
        tok += ch;
        i += 1;
        if (ch === quote) {
          quote = null;
        }
      } else {
        if (/\s/.test(ch)) break;
        if (ch === '"' || ch === "'") {
          quote = ch;
          tok += ch;
          i += 1;
          continue;
        }
        tok += ch;
        i += 1;
      }
    }
    if (tok) out.push(tok);
  }
  return out;
}

function unquoteQueryValue(str) {
  const s = String(str || "");
  if (s.length >= 2 && ((s[0] === '"' && s[s.length - 1] === '"') || (s[0] === "'" && s[s.length - 1] === "'"))) {
    return { text: s.slice(1, -1).replace(/\\(.)/g, "$1"), quoted: true };
  }
  if (s.length >= 1 && (s[0] === '"' || s[0] === "'")) {
    return { text: s.slice(1).replace(/\\(.)/g, "$1"), quoted: true };
  }
  return { text: s, quoted: false };
}

function parseRangeSpec(raw) {
  const m = raw.match(/^(\d+)(?:-(\d+))?$/);
  if (!m) return null;
  const lo = Number(m[1]);
  const hi = m[2] !== undefined ? Number(m[2]) : lo;
  return [Math.min(lo, hi), Math.max(lo, hi)];
}

function parseMsSpec(raw) {
  const rng = raw.match(/^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$/);
  if (rng) {
    const a = Number(rng[1]);
    const b = Number(rng[2]);
    return { op: "range", lo: Math.min(a, b), hi: Math.max(a, b) };
  }
  const cmp = raw.match(/^(>=|<=|>|<)?(\d+(?:\.\d+)?)$/);
  if (!cmp) return null;
  return { op: cmp[1] || ">=", val: Number(cmp[2]) };
}

function wildcardToRegex(pattern) {
  const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return new RegExp(`^${escaped}$`, "i");
}

function parseQueryToken(rawToken) {
  const raw = String(rawToken || "").trim();
  if (!raw) return null;
  let body = raw;
  let negated = false;
  if (body.startsWith("-") && body.length > 1) {
    negated = true;
    body = body.slice(1);
  }
  const uqBody = unquoteQueryValue(body);
  if (uqBody.quoted) {
    return {
      raw,
      field: "text",
      value: uqBody.text.toLowerCase(),
      quoted: true,
      negated,
      invalid: !uqBody.text,
    };
  }
  const colonIdx = body.indexOf(":");
  if (colonIdx > 0) {
    const candField = body.slice(0, colonIdx).toLowerCase();
    const restRaw = body.slice(colonIdx + 1);
    const rest = unquoteQueryValue(restRaw).text;
    if (QUERY_FIELDS.has(candField)) {
      const field = candField === "type" ? "kind" : candField === "code" ? "exit" : candField;
      if (!rest) {
        return { raw, field, value: "", negated, invalid: true };
      }
      if (field === "kind") {
        const allowed = new Set(["user", "assistant", "message", "tool", "subtool", "context", "compacted", "error"]);
        const parts = rest.toLowerCase().split("|").filter(Boolean);
        const invalid = !parts.length || parts.some((p) => !allowed.has(p));
        return { raw, field, value: rest.toLowerCase(), parts, negated, invalid };
      }
      if (field === "status") {
        const allowed = new Set(["ok", "error", "running"]);
        const parts = rest.toLowerCase().split("|").filter(Boolean);
        const invalid = !parts.length || parts.some((p) => !allowed.has(p));
        return { raw, field, value: rest.toLowerCase(), parts, negated, invalid };
      }
      if (field === "turn" || field === "step") {
        const rng = parseRangeSpec(rest);
        return { raw, field, value: rest, range: rng, negated, invalid: !rng };
      }
      if (field === "ms") {
        const spec = parseMsSpec(rest);
        return { raw, field, value: rest, msSpec: spec, negated, invalid: !spec };
      }
      if (field === "exit") {
        const parts = rest.split("|").filter(Boolean);
        const invalid = !parts.length || parts.some((p) => p !== "*" && !/^-?\d+$/.test(p));
        return { raw, field, value: rest, parts, negated, invalid };
      }
      if (field === "tool") {
        const parts = rest.split("|").filter(Boolean);
        return {
          raw,
          field,
          value: rest,
          regexes: parts.map((p) => wildcardToRegex(p)),
          negated,
          invalid: parts.length === 0,
        };
      }
      return { raw, field, value: rest.toLowerCase(), quoted: unquoteQueryValue(restRaw).quoted, negated, invalid: false };
    }
  }
  return { raw, field: "text", value: body.toLowerCase(), quoted: false, negated, invalid: false };
}

function parseQueryTokens(tokenStrings) {
  const out = [];
  for (const raw of tokenStrings || []) {
    const parsed = parseQueryToken(raw);
    if (parsed) out.push(parsed);
  }
  return out;
}

function extractFreeTextTerms(parsedTokens) {
  const terms = [];
  for (const tok of parsedTokens || []) {
    if (!tok.invalid && !tok.negated && tok.field === "text" && tok.value) {
      if (!terms.includes(tok.value)) terms.push(tok.value);
    }
  }
  return terms;
}

function extractFreeTextQuery(parsedTokens) {
  const parts = [];
  for (const tok of parsedTokens || []) {
    if (!tok.invalid && !tok.negated && tok.field === "text" && tok.value) {
      if (tok.quoted || /\s/.test(tok.value)) {
        parts.push(`"${tok.value.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`);
      } else {
        parts.push(tok.value);
      }
    }
  }
  return parts.join(" ").trim();
}

function evaluateQueryToken(row, tok, serverMatchMap) {
  if (!tok || tok.invalid) return true;
  let hit = false;
  if (tok.field === "kind") {
    hit = tok.parts.some((p) => {
      if (p === "message" || p === "assistant") return row.kind === "assistant";
      if (p === "compacted") return row.kind === "context" && Boolean(row.is_checkpoint);
      if (p === "error") return Boolean(row.is_error);
      return row.kind === p;
    });
  } else if (tok.field === "tool") {
    if (row.kind === "tool" || row.kind === "subtool") {
      hit = tok.regexes.some(
        (rx) =>
          (row.tool_name && rx.test(row.tool_name)) ||
          (row.orchestration_tool && rx.test(row.orchestration_tool))
      );
    }
  } else if (tok.field === "status") {
    hit = tok.parts.some((p) => {
      if (p === "running") return row.status === "RUNNING";
      if (p === "error") return Boolean(row.is_error);
      if (p === "ok") return !row.is_error && row.status !== "RUNNING";
      return false;
    });
  } else if (tok.field === "turn") {
    const tn = Number(row.turn);
    hit = Number.isFinite(tn) && tn >= tok.range[0] && tn <= tok.range[1];
  } else if (tok.field === "step") {
    const st = Number(row.step_index);
    hit = Number.isFinite(st) && st >= tok.range[0] && st <= tok.range[1];
  } else if (tok.field === "ms") {
    if (row.duration_s !== null && row.duration_s !== undefined) {
      const ms = Number(row.duration_s) * 1000;
      const sp = tok.msSpec;
      if (Number.isFinite(ms)) {
        if (sp.op === "range") hit = ms >= sp.lo && ms <= sp.hi;
        else if (sp.op === ">") hit = ms > sp.val;
        else if (sp.op === ">=") hit = ms >= sp.val;
        else if (sp.op === "<") hit = ms < sp.val;
        else if (sp.op === "<=") hit = ms <= sp.val;
      }
    }
  } else if (tok.field === "exit") {
    if (row.exit_code !== null && row.exit_code !== undefined) {
      const ec = String(row.exit_code);
      hit = tok.parts.some((p) => p === "*" || p === ec);
    }
  } else if (tok.field === "args") {
    const hay = `${row.args_preview || ""} ${row.file_path || ""} ${row.kind === "user" || row.kind === "context" ? row.text || "" : ""}`.toLowerCase();
    hit = hay.includes(tok.value);
  } else if (tok.field === "result") {
    const hay = `${row.result_preview || ""} ${row.kind === "assistant" ? row.text || "" : ""}`.toLowerCase();
    hit = hay.includes(tok.value);
  } else if (tok.field === "error") {
    if (row.is_error) {
      const hay = `${row.result_preview || ""} ${row.text || ""}`.toLowerCase();
      hit = hay.includes(tok.value);
    }
  } else if (tok.field === "text") {
    const badgeStr = typeof localizedBadge === "function" ? localizedBadge(row) : row.badge || "";
    const hay = `${badgeStr} ${row.tool_name || ""} ${row.orchestration_tool || ""} ${row.args_preview || ""} ${row.result_preview || ""} ${row.text || ""} ${row.file_path || ""}`.toLowerCase();
    const localHit = hay.includes(tok.value);
    hit = tok.negated ? localHit : localHit || Boolean(serverMatchMap && serverMatchMap.has(row.id));
  }
  return tok.negated ? !hit : hit;
}

function rowMatchesQuery(row, parsedTokens, serverMatchMap) {
  if (!parsedTokens || !parsedTokens.length) return true;
  for (const tok of parsedTokens) {
    if (!evaluateQueryToken(row, tok, serverMatchMap)) return false;
  }
  return true;
}

function rowMatchesLocal(row, q) {
  const terms = Array.isArray(q) ? q.filter(Boolean) : q ? [String(q).toLowerCase()] : [];
  if (!terms.length) return true;
  const hay = `${localizedBadge(row)} ${row.tool_name || ""} ${row.orchestration_tool || ""} ${row.args_preview || ""} ${row.result_preview || ""} ${row.text || ""} ${row.file_path || ""}`.toLowerCase();
  return terms.every((term) => hay.includes(term));
}

function rowMatchesToolFilter(row) {
  if (!state.toolFilter) return true;
  if (!row) return false;
  return row.tool_name === state.toolFilter || row.orchestration_tool === state.toolFilter;
}

function queryChipClass(tok) {
  if (!tok) return "";
  if (tok.invalid) return "qchip-warn";
  if (tok.field === "tool") return "qchip-tool";
  if (tok.field === "error") return "qchip-error";
  if (tok.field === "status") {
    if (tok.value.includes("error")) return "qchip-error";
    if (tok.value.includes("running")) return "qchip-warn";
    return "qchip-ok";
  }
  if (tok.field === "kind") {
    if (tok.value.includes("error")) return "qchip-error";
    if (tok.value.includes("tool")) return "qchip-tool";
    if (tok.value.includes("assistant") || tok.value.includes("message")) return "qchip-assistant";
    if (tok.value.includes("user")) return "qchip-user";
    if (tok.value.includes("context") || tok.value.includes("compacted")) return "qchip-context";
  }
  if (tok.field === "exit" && tok.value !== "0") return "qchip-error";
  if (tok.field === "ms") return "qchip-warn";
  return "qchip-accent";
}

function getActiveQueryTokens() {
  const combined = [...state.queryTokens];
  const draft = state.search.trim();
  if (draft) {
    for (const part of tokenizeQueryString(draft)) {
      combined.push(part);
    }
  }
  return parseQueryTokens(combined);
}

function hasAnyActiveFilter() {
  return Boolean(
    getRangeBounds() ||
      state.errorsOnly ||
      state.toolFilter ||
      state.kindFilter ||
      state.queryTokens.length ||
      state.search.trim()
  );
}

function addQueryToken(tokenStr) {
  const clean = String(tokenStr || "").trim();
  if (!clean) return;
  if (!state.queryTokens.includes(clean)) {
    state.queryTokens.push(clean);
  }
  renderToolbar();
  renderTimeline();
  renderLedger();
  scheduleServerSearch();
}

function removeQueryToken(index) {
  if (index < 0 || index >= state.queryTokens.length) return;
  state.queryTokens.splice(index, 1);
  renderToolbar();
  renderTimeline();
  renderLedger();
  scheduleServerSearch();
}

function clearAllQueryFilters() {
  const prevTokens = [...state.queryTokens];
  const prevSearch = state.search;
  const prevErrors = state.errorsOnly;
  const prevTool = state.toolFilter;
  const prevKind = state.kindFilter;
  const prevRangeStart = state.rangeStart;
  const prevRangeEnd = state.rangeEnd;

  state.queryTokens = [];
  state.search = "";
  clearTimeout(state.localFilterTimer);
  state.localFilterTimer = null;
  state.errorsOnly = false;
  state.toolFilter = null;
  state.kindFilter = null;
  state.rangeStart = null;
  state.rangeEnd = null;
  state.serverSearchMatches.clear();
  el("search-input").value = "";
  closeQuerySuggest();
  renderAll();
  showToast(t("filtersCleared"), () => {
    state.queryTokens = prevTokens;
    state.search = prevSearch;
    state.errorsOnly = prevErrors;
    state.toolFilter = prevTool;
    state.kindFilter = prevKind;
    state.rangeStart = prevRangeStart;
    state.rangeEnd = prevRangeEnd;
    el("search-input").value = prevSearch;
    renderAll();
    scheduleServerSearch();
  });
}

function computeQuerySuggestions() {
  const raw = state.search;
  const lastSpace = raw.search(/\S+$/);
  const word = lastSpace === -1 ? "" : raw.slice(lastSpace);
  const neg = word.startsWith("-") ? "-" : "";
  const body = neg ? word.slice(1) : word;
  const bodyLow = body.toLowerCase();
  const rows = state.trajectory?.rows || [];
  const toolStats = state.trajectory?.tool_stats || [];
  const turns = state.trajectory?.turns || [];
  const items = [];

  const pushItem = (field, value, meta, commit) => {
    items.push({
      field,
      value,
      meta: meta !== undefined && meta !== null ? String(meta) : "",
      insert: `${neg}${field}${value}`,
      commit: Boolean(commit),
    });
  };

  if (bodyLow.startsWith("tool:")) {
    const pfx = bodyLow.slice(5);
    for (const st of toolStats) {
      if (!pfx || st.name.toLowerCase().includes(pfx)) {
        pushItem("tool:", st.name, `${st.count}`, true);
      }
    }
    return items.slice(0, 12);
  }
  if (bodyLow.startsWith("kind:") || bodyLow.startsWith("type:")) {
    const fieldPfx = bodyLow.startsWith("type:") ? "type:" : "kind:";
    const pfx = bodyLow.slice(5);
    const counts = { user: 0, assistant: 0, tool: 0, subtool: 0, context: 0, compacted: 0, error: 0 };
    for (const r of rows) {
      if (r.kind in counts) counts[r.kind] += 1;
      if (r.kind === "context" && r.is_checkpoint) counts.compacted += 1;
      if (r.is_error && r.kind !== "error") counts.error += 1;
    }
    for (const [k, cnt] of Object.entries(counts)) {
      if (cnt > 0 && (!pfx || k.includes(pfx))) {
        pushItem(fieldPfx, k, `${cnt}`, true);
      }
    }
    return items;
  }
  if (bodyLow.startsWith("status:")) {
    const pfx = bodyLow.slice(7);
    const errC = rows.filter((r) => r.is_error).length;
    const runC = rows.filter((r) => r.status === "RUNNING").length;
    const okC = rows.filter((r) => !r.is_error && r.status !== "RUNNING").length;
    for (const [k, cnt] of [["error", errC], ["running", runC], ["ok", okC]]) {
      if (!pfx || k.includes(pfx)) pushItem("status:", k, `${cnt}`, true);
    }
    return items;
  }
  if (bodyLow.startsWith("turn:")) {
    const pfx = bodyLow.slice(5);
    for (const tr of turns.slice(0, 10)) {
      const s = String(tr.turn);
      if (!pfx || s.startsWith(pfx)) pushItem("turn:", s, `${tr.steps} ${t("steps")}`, true);
    }
    return items;
  }
  if (bodyLow.startsWith("ms:")) {
    const pfx = bodyLow.slice(3);
    for (const v of [">500", ">1000", ">5000", "<200"]) {
      if (!pfx || v.startsWith(pfx)) pushItem("ms:", v, "", true);
    }
    return items;
  }
  if (bodyLow.startsWith("exit:") || bodyLow.startsWith("code:")) {
    const fieldPfx = bodyLow.startsWith("code:") ? "code:" : "exit:";
    const pfx = bodyLow.slice(5);
    const codes = new Map();
    for (const r of rows) {
      if (r.exit_code !== null && r.exit_code !== undefined) {
        const k = String(r.exit_code);
        codes.set(k, (codes.get(k) || 0) + 1);
      }
    }
    if (!pfx || "*".startsWith(pfx)) pushItem(fieldPfx, "*", `${[...codes.values()].reduce((a, b) => a + b, 0)}`, true);
    for (const [c, cnt] of codes.entries()) {
      if (!pfx || c.startsWith(pfx)) pushItem(fieldPfx, c, `${cnt}`, true);
    }
    return items;
  }

  const fieldDefs = [
    ["tool:", "edit_file", toolStats.length ? `${toolStats.length}` : "", false],
    ["status:", "error", `${rows.filter((r) => r.is_error).length}`, true],
    ["kind:", "tool", `${rows.filter((r) => r.kind === "tool").length}`, true],
    ["ms:", ">1000", `${rows.filter((r) => (r.duration_s || 0) * 1000 > 1000).length}`, true],
    ["turn:", "1", turns.length ? `1-${turns.length}` : "", false],
    ["exit:", "*", "", false],
    ["args:", "", "", false],
    ["result:", "", "", false],
  ];

  if (!bodyLow) {
    const errC = rows.filter((r) => r.is_error).length;
    const runC = rows.filter((r) => r.status === "RUNNING").length;
    const slowC = rows.filter((r) => (r.duration_s || 0) * 1000 > 1000).length;
    if (errC > 0) pushItem("status:", "error", `${errC}`, true);
    if (runC > 0) pushItem("status:", "running", `${runC}`, true);
    if (slowC > 0) pushItem("ms:", ">1000", `${slowC}`, true);
    for (const st of toolStats.slice(0, 4)) {
      pushItem("tool:", st.name, `${st.count}`, true);
    }
    for (const [f, , meta] of fieldDefs) {
      if (f === "status:" && errC > 0) continue;
      if (f === "ms:" && slowC > 0) continue;
      pushItem(f, "", meta, false);
    }
    return items.slice(0, 10);
  }

  for (const [f, , meta] of fieldDefs) {
    if (f.startsWith(bodyLow)) pushItem(f, "", meta, false);
  }
  for (const st of toolStats) {
    if (st.name.toLowerCase().includes(bodyLow)) {
      pushItem("tool:", st.name, `${st.count}`, true);
    }
  }
  return items.slice(0, 10);
}

function closeQuerySuggest() {
  state.suggestOpen = false;
  state.suggestItems = [];
  state.suggestIdx = -1;
  el("query-suggest").hidden = true;
  el("search-input").setAttribute("aria-expanded", "false");
}

function renderQuerySuggest() {
  const box = el("query-suggest");
  const inp = el("search-input");
  if (!state.suggestOpen) {
    box.hidden = true;
    inp.setAttribute("aria-expanded", "false");
    return;
  }
  const items = computeQuerySuggestions();
  state.suggestItems = items;
  if (!items.length) {
    box.hidden = true;
    inp.setAttribute("aria-expanded", "false");
    return;
  }
  if (state.suggestIdx >= items.length) state.suggestIdx = items.length - 1;
  box.innerHTML =
    items
      .map(
        (it, idx) =>
          `<button class="qs-item${idx === state.suggestIdx ? " active" : ""}" type="button" role="option" aria-selected="${idx === state.suggestIdx}" data-qs-idx="${idx}">
            <span class="qs-left"><span class="qs-field">${esc(it.field)}</span><span class="qs-val">${esc(it.value)}</span></span>
            ${it.meta ? `<span class="qs-meta">${esc(it.meta)}</span>` : ""}
          </button>`
      )
      .join("") +
    `<div class="qs-hint"><span>${esc(t("suggestHint"))}</span></div>`;
  const wrapRect = el("query-wrap").getBoundingClientRect();
  box.classList.toggle("align-left", wrapRect.right < 320);
  box.hidden = false;
  inp.setAttribute("aria-expanded", "true");
}

function applySuggestion(item, commitNow) {
  if (!item) return;
  const raw = state.search;
  const lastSpace = raw.search(/\S+$/);
  const prefix = lastSpace === -1 ? (raw.trim() ? `${raw.trim()} ` : "") : raw.slice(0, lastSpace);
  if (commitNow && item.commit) {
    const preTokens = tokenizeQueryString(prefix);
    for (const pt of preTokens) {
      if (!state.queryTokens.includes(pt)) state.queryTokens.push(pt);
    }
    if (!state.queryTokens.includes(item.insert)) state.queryTokens.push(item.insert);
    state.search = "";
    clearTimeout(state.localFilterTimer);
    state.localFilterTimer = null;
    el("search-input").value = "";
    closeQuerySuggest();
    renderToolbar();
    renderTimeline();
    renderLedger();
    scheduleServerSearch();
  } else {
    state.search = `${prefix}${item.insert}`;
    clearTimeout(state.localFilterTimer);
    state.localFilterTimer = null;
    const inp = el("search-input");
    inp.value = state.search;
    inp.focus();
    state.suggestIdx = -1;
    renderQuerySuggest();
    renderTimeline();
    renderLedger();
    scheduleServerSearch();
  }
}

function commitSearchInputToChips() {
  const tokens = tokenizeQueryString(state.search);
  if (!tokens.length) return;
  clearTimeout(state.localFilterTimer);
  state.localFilterTimer = null;
  for (const tok of tokens) {
    if (!state.queryTokens.includes(tok)) state.queryTokens.push(tok);
  }
  state.search = "";
  el("search-input").value = "";
  closeQuerySuggest();
  renderToolbar();
  renderTimeline();
  renderLedger();
  scheduleServerSearch();
}
