import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");

const JS_MODULES = [
  "i18n.js",
  "state.js",
  "format.js",
  "query.js",
  "timeline.js",
  "render.js",
  "app.js",
];

const VOID_TAGS = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "line", "polyline"]);

function decodeEntities(str) {
  return String(str)
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
}

function camelToKebab(prop) {
  return String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
}

function kebabToCamel(attr) {
  return String(attr).replace(/-([a-z0-9])/g, (_, c) => c.toUpperCase());
}

function unescapeCssValue(val) {
  return val.replace(/\\(.)/g, "$1");
}

function matchSimpleSelector(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  let rest = sel.trim();
  if (!rest) return false;

  const tagMatch = rest.match(/^[a-zA-Z][a-zA-Z0-9_-]*/);
  if (tagMatch) {
    if (el.tagName !== tagMatch[0].toUpperCase()) return false;
    rest = rest.slice(tagMatch[0].length);
  }

  while (rest.length > 0) {
    if (rest[0] === "#") {
      const m = rest.match(/^#([a-zA-Z0-9_-]+)/);
      if (!m || el.id !== m[1]) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === ".") {
      const m = rest.match(/^\.([a-zA-Z0-9_-]+)/);
      if (!m || !el._classes.has(m[1])) return false;
      rest = rest.slice(m[0].length);
    } else if (rest[0] === "[") {
      const m = rest.match(/^\[([a-zA-Z0-9_-]+)(?:=(?:"((?:\\.|[^"])*)"|'((?:\\.|[^'])*)'|([^\]]+)))?\]/);
      if (!m) return false;
      const attrName = m[1].toLowerCase();
      const expected = m[2] !== undefined ? unescapeCssValue(m[2]) : m[3] !== undefined ? unescapeCssValue(m[3]) : m[4];
      if (!el.hasAttribute(attrName)) return false;
      if (expected !== undefined && el.getAttribute(attrName) !== expected) return false;
      rest = rest.slice(m[0].length);
    } else {
      return false;
    }
  }
  return true;
}

function matchSelector(el, selectorList) {
  for (const raw of selectorList.split(",")) {
    const parts = raw.trim().split(/\s+/).filter(Boolean);
    if (!parts.length) continue;
    if (!matchSimpleSelector(el, parts[parts.length - 1])) continue;
    let cur = el.parentNode;
    let idx = parts.length - 2;
    while (idx >= 0 && cur) {
      if (cur.nodeType === 1 && matchSimpleSelector(cur, parts[idx])) {
        idx -= 1;
      }
      cur = cur.parentNode;
    }
    if (idx < 0) return true;
  }
  return false;
}

class MiniText {
  constructor(text, ownerDocument) {
    this.nodeType = 3;
    this.textContent = text;
    this.parentNode = null;
    this.ownerDocument = ownerDocument;
  }
}

class MiniElement {
  constructor(tagName, ownerDocument) {
    this.nodeType = 1;
    this.tagName = String(tagName).toUpperCase();
    this.ownerDocument = ownerDocument;
    this.parentNode = null;
    this.childNodes = [];
    this._attrs = new Map();
    this._classes = new Set();
    this._listeners = new Map();
    this._styles = new Map();
    this._capturedPointers = new Set();
    this._value = "";
    this._checked = false;
    this._disabled = false;
    this._hidden = false;
    this._scrollTop = 0;
    this._clientHeight = 600;
    this._rect = { left: 0, top: 0, width: 200, height: 32, right: 200, bottom: 32 };
    this._innerHTMLWrites = 0;
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.scrollIntoViewCalls = [];

    this.classList = {
      add: (...cls) => {
        for (const c of cls) if (c) this._classes.add(c);
        this._syncClassAttr();
      },
      remove: (...cls) => {
        for (const c of cls) this._classes.delete(c);
        this._syncClassAttr();
      },
      toggle: (c, force) => {
        if (force === undefined) {
          if (this._classes.has(c)) {
            this._classes.delete(c);
            this._syncClassAttr();
            return false;
          }
          this._classes.add(c);
          this._syncClassAttr();
          return true;
        }
        if (force) this._classes.add(c);
        else this._classes.delete(c);
        this._syncClassAttr();
        return Boolean(force);
      },
      contains: (c) => this._classes.has(c),
    };

    this.style = new Proxy(this._styles, {
      get: (target, prop) => {
        if (prop === "setProperty") return (k, v) => target.set(String(k), String(v));
        if (prop === "removeProperty") return (k) => target.delete(String(k));
        if (prop === "getPropertyValue") return (k) => target.get(String(k)) || "";
        return target.get(camelToKebab(prop)) || "";
      },
      set: (target, prop, val) => {
        target.set(camelToKebab(prop), String(val));
        return true;
      },
    });

    this.dataset = new Proxy(this, {
      get: (target, prop) => {
        if (typeof prop !== "string") return undefined;
        return target.getAttribute(`data-${camelToKebab(prop)}`) ?? undefined;
      },
      set: (target, prop, val) => {
        target.setAttribute(`data-${camelToKebab(prop)}`, String(val));
        return true;
      },
    });
  }

  _syncClassAttr() {
    if (this._classes.size) this._attrs.set("class", [...this._classes].join(" "));
    else this._attrs.delete("class");
  }

  get children() {
    return this.childNodes.filter((n) => n.nodeType === 1);
  }

  get id() {
    return this._attrs.get("id") || "";
  }
  set id(v) {
    this.setAttribute("id", String(v));
  }

  get hidden() {
    return this._hidden;
  }
  set hidden(v) {
    this._hidden = Boolean(v);
    if (this._hidden) this._attrs.set("hidden", "");
    else this._attrs.delete("hidden");
  }

  get disabled() {
    return this._disabled;
  }
  set disabled(v) {
    this._disabled = Boolean(v);
    if (this._disabled) this._attrs.set("disabled", "");
    else this._attrs.delete("disabled");
  }

  get checked() {
    return this._checked;
  }
  set checked(v) {
    this._checked = Boolean(v);
    if (this._checked) this._attrs.set("checked", "");
    else this._attrs.delete("checked");
  }

  get value() {
    if (this.tagName === "SELECT") {
      if (this._value) return this._value;
      const opts = this.querySelectorAll("option");
      const sel = opts.find((o) => o.hasAttribute("selected")) || opts[0];
      return sel ? sel.getAttribute("value") || "" : "";
    }
    return this._value;
  }
  set value(v) {
    this._value = String(v);
  }

  get placeholder() {
    return this._attrs.get("placeholder") || "";
  }
  set placeholder(v) {
    this._attrs.set("placeholder", String(v));
  }

  get title() {
    return this._attrs.get("title") || "";
  }
  set title(v) {
    this._attrs.set("title", String(v));
  }

  get lang() {
    return this._attrs.get("lang") || "";
  }
  set lang(v) {
    this._attrs.set("lang", String(v));
  }

  get scrollTop() {
    return this._scrollTop;
  }
  set scrollTop(v) {
    this._scrollTop = Math.max(0, Number(v) || 0);
  }

  get clientHeight() {
    return this._clientHeight;
  }

  get offsetHeight() {
    if (this.tagName === "TR") {
      if (this._classes.has("virt-spacer")) {
        const td = this.querySelector("td");
        const h = parseFloat(td?.style.height || "0");
        return Number.isFinite(h) ? h : 0;
      }
      if (this._classes.has("inline-detail-row")) return 340;
      return 30;
    }
    return this._rect.height;
  }

  get offsetWidth() {
    return this._rect.width;
  }

  get offsetTop() {
    if (!this.parentNode) return 0;
    let y = 0;
    for (const sib of this.parentNode.children) {
      if (sib === this) return y;
      y += sib.offsetHeight;
    }
    return y;
  }

  get scrollHeight() {
    if (this.id === "table-pane") {
      const tbody = this.querySelector("#ledger-body");
      if (!tbody) return 0;
      let total = 28;
      for (const tr of tbody.children) total += tr.offsetHeight;
      return total;
    }
    return this._clientHeight;
  }

  setAttribute(name, value) {
    const key = String(name).toLowerCase();
    const val = String(value);
    if (key === "id") {
      const oldId = this._attrs.get("id");
      if (oldId && this.ownerDocument._byId.get(oldId) === this) {
        this.ownerDocument._byId.delete(oldId);
      }
      this._attrs.set("id", val);
      if (val) this.ownerDocument._byId.set(val, this);
      return;
    }
    this._attrs.set(key, val);
    if (key === "class") {
      this._classes = new Set(val.split(/\s+/).filter(Boolean));
    } else if (key === "hidden") {
      this._hidden = true;
    } else if (key === "disabled") {
      this._disabled = true;
    } else if (key === "checked") {
      this._checked = true;
    } else if (key === "value") {
      this._value = val;
    } else if (key === "style") {
      this._styles.clear();
      for (const part of val.split(";")) {
        const idx = part.indexOf(":");
        if (idx > 0) {
          this._styles.set(part.slice(0, idx).trim().toLowerCase(), part.slice(idx + 1).trim());
        }
      }
    }
  }

  getAttribute(name) {
    const key = String(name).toLowerCase();
    return this._attrs.has(key) ? this._attrs.get(key) : null;
  }

  hasAttribute(name) {
    return this._attrs.has(String(name).toLowerCase());
  }

  removeAttribute(name) {
    const key = String(name).toLowerCase();
    this._attrs.delete(key);
    if (key === "hidden") this._hidden = false;
    if (key === "disabled") this._disabled = false;
    if (key === "checked") this._checked = false;
  }

  appendChild(node) {
    node.parentNode = this;
    this.childNodes.push(node);
    this._indexSubtree(node);
    return node;
  }

  removeChild(node) {
    const idx = this.childNodes.indexOf(node);
    if (idx >= 0) {
      this.childNodes.splice(idx, 1);
      node.parentNode = null;
    }
    return node;
  }

  _indexSubtree(node) {
    if (node.nodeType !== 1) return;
    const id = node._attrs.get("id");
    if (id) this.ownerDocument._byId.set(id, node);
    for (const c of node.childNodes) this._indexSubtree(c);
  }

  contains(other) {
    let cur = other;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }

  get textContent() {
    let out = "";
    for (const n of this.childNodes) {
      out += n.nodeType === 3 ? n.textContent : n.textContent;
    }
    return out;
  }

  set textContent(v) {
    this.childNodes = [];
    if (v !== "" && v !== null && v !== undefined) {
      this.appendChild(new MiniText(String(v), this.ownerDocument));
    }
  }

  get innerHTML() {
    return this._lastInnerHTML || this.textContent;
  }

  set innerHTML(html) {
    this._innerHTMLWrites += 1;
    this._lastInnerHTML = String(html);
    this.childNodes = [];
    parseHtmlInto(this, String(html), this.ownerDocument);
    if (this.tagName === "SELECT") {
      const opts = this.querySelectorAll("option");
      const sel = opts.find((o) => o.hasAttribute("selected")) || opts[0];
      this._value = sel ? sel.getAttribute("value") || "" : "";
    }
  }

  matches(sel) {
    return matchSelector(this, sel);
  }

  closest(sel) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchSelector(cur, sel)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }

  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const c of node.childNodes) {
        if (c.nodeType === 1) {
          if (matchSelector(c, sel)) out.push(c);
          walk(c);
        }
      }
    };
    walk(this);
    return out;
  }

  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }

  addEventListener(type, fn) {
    const list = this._listeners.get(type) || [];
    list.push(fn);
    this._listeners.set(type, list);
  }

  removeEventListener(type, fn) {
    const list = this._listeners.get(type);
    if (!list) return;
    const idx = list.indexOf(fn);
    if (idx >= 0) list.splice(idx, 1);
  }

  dispatchEvent(ev) {
    const event = {
      type: ev.type,
      bubbles: ev.bubbles !== false,
      defaultPrevented: false,
      _stopped: false,
      target: ev.target || this,
      currentTarget: this,
      preventDefault() {
        this.defaultPrevented = true;
      },
      stopPropagation() {
        this._stopped = true;
      },
      ...ev,
    };
    let cur = this;
    while (cur) {
      event.currentTarget = cur;
      const list = cur._listeners?.get(event.type);
      if (list) {
        for (const fn of [...list]) fn(event);
      }
      if (event._stopped || !event.bubbles) break;
      cur = cur.parentNode || (cur !== this.ownerDocument ? this.ownerDocument : null);
    }
    return !event.defaultPrevented;
  }

  focus() {
    this.ownerDocument.activeElement = this;
  }
  blur() {
    if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = null;
  }
  select() {}
  setSelectionRange(s, e) {
    this.selectionStart = s;
    this.selectionEnd = e;
  }
  getBoundingClientRect() {
    return { ...this._rect };
  }
  setPointerCapture(id) {
    this._capturedPointers.add(id);
  }
  releasePointerCapture(id) {
    this._capturedPointers.delete(id);
  }
  hasPointerCapture(id) {
    return this._capturedPointers.has(id);
  }
  showPopover() {}
  hidePopover() {}
  scrollTo(opts) {
    if (typeof opts === "object" && opts && typeof opts.top === "number") {
      if (opts.behavior === "smooth") {
        const start = this._scrollTop;
        const target = opts.top;
        this._scrollTop = Math.round(start + (target - start) * 0.2);
        this.dispatchEvent({ type: "scroll", bubbles: false });
        this._scrollTop = target;
        this.dispatchEvent({ type: "scroll", bubbles: false });
        this.dispatchEvent({ type: "scrollend", bubbles: false });
      } else {
        this._scrollTop = opts.top;
      }
    }
  }
  scrollIntoView(opts) {
    this.scrollIntoViewCalls.push(opts || {});
  }
}

function parseHtmlInto(root, html, doc) {
  const stack = [root];
  const tokenRe = /<!--[\s\S]*?-->|<\/([a-zA-Z][a-zA-Z0-9_-]*)\s*>|<([a-zA-Z][a-zA-Z0-9_-]*)((?:\s+[^<>]*?)?)(\/?)>|([^<]+)/g;
  let m;
  while ((m = tokenRe.exec(html)) !== null) {
    if (m[0].startsWith("<!--")) continue;
    if (m[1]) {
      const closing = m[1].toUpperCase();
      for (let i = stack.length - 1; i >= 1; i--) {
        if (stack[i].tagName === closing) {
          stack.length = i;
          break;
        }
      }
    } else if (m[2]) {
      const tag = m[2].toLowerCase();
      const el = new MiniElement(tag, doc);
      const attrStr = m[3] || "";
      const selfClose = Boolean(m[4]) || VOID_TAGS.has(tag);
      const attrRe = /([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
      let am;
      while ((am = attrRe.exec(attrStr)) !== null) {
        const k = am[1];
        const v = am[2] !== undefined ? decodeEntities(am[2]) : am[3] !== undefined ? decodeEntities(am[3]) : am[4] !== undefined ? decodeEntities(am[4]) : "";
        el.setAttribute(k, v);
      }
      stack[stack.length - 1].appendChild(el);
      if (!selfClose) stack.push(el);
    } else if (m[5]) {
      const text = decodeEntities(m[5]);
      if (text) stack[stack.length - 1].appendChild(new MiniText(text, doc));
    }
  }
}

function createHarness({
  innerWidth = 1280,
  innerHeight = 800,
  hostCapabilities = null,
  toolHandlers = {},
  downloadFileHandler = null,
  hostLocale = "en-US",
} = {}) {
  const doc = {
    nodeType: 9,
    hidden: false,
    activeElement: null,
    _byId: new Map(),
    _listeners: new Map(),
    getElementById(id) {
      return this._byId.get(id) || null;
    },
    createElement(tag) {
      return new MiniElement(tag, this);
    },
    addEventListener(type, fn) {
      const list = this._listeners.get(type) || [];
      list.push(fn);
      this._listeners.set(type, list);
    },
    removeEventListener(type, fn) {
      const list = this._listeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchEvent(ev) {
      const event = {
        type: ev.type,
        defaultPrevented: false,
        _stopped: false,
        target: ev.target || this.body,
        currentTarget: this,
        preventDefault() {
          this.defaultPrevented = true;
        },
        stopPropagation() {
          this._stopped = true;
        },
        ...ev,
      };
      const list = this._listeners.get(event.type);
      if (list) for (const fn of [...list]) fn(event);
      return !event.defaultPrevented;
    },
    elementFromPoint() {
      return null;
    },
    execCommand() {
      return true;
    },
  };
  doc.documentElement = new MiniElement("html", doc);
  doc.body = new MiniElement("body", doc);
  doc.documentElement.appendChild(doc.body);

  const tpl = fs.readFileSync(path.join(ROOT, "ui", "template.html"), "utf8");
  const bodyMatch = tpl.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  assert.ok(bodyMatch, "template.html body missing");
  const cleanBody = bodyMatch[1].replace(/<script[\s\S]*?<\/script>/gi, "");
  parseHtmlInto(doc.body, cleanBody, doc);

  const track = doc.getElementById("timeline-track");
  track._rect = { left: 100, top: 40, width: 1000, height: 48, right: 1100, bottom: 88 };
  const tablePane = doc.getElementById("table-pane");
  tablePane._clientHeight = 600;
  tablePane._rect = { left: 0, top: 100, width: 800, height: 600, right: 800, bottom: 700 };

  const winListeners = new Map();
  const win = {
    innerWidth,
    innerHeight,
    addEventListener(type, fn) {
      const list = winListeners.get(type) || [];
      list.push(fn);
      winListeners.set(type, list);
    },
    dispatchEvent(ev) {
      for (const fn of winListeners.get(ev.type) || []) fn(ev);
    },
  };

  const timers = new Set();
  const intervals = new Set();
  let rafSeq = 1;
  const rafQueue = new Map();
  const clipboardWrites = [];
  const toolCalls = [];
  const downloadCalls = [];

  class MockApp {
    constructor() {
      this.ontoolinput = null;
      this.ontoolresult = null;
      this.onhostcontextchanged = null;
    }
    async connect() {
      return true;
    }
    getHostContext() {
      return { theme: "dark", locale: hostLocale };
    }
    getHostCapabilities() {
      return hostCapabilities;
    }
    async callServerTool({ name, arguments: args }) {
      toolCalls.push({ name, arguments: args });
      const handler = toolHandlers[name];
      if (!handler) return { structuredContent: {} };
      return handler(args);
    }
    async downloadFile(payload) {
      downloadCalls.push(payload);
      if (downloadFileHandler) return downloadFileHandler(payload);
      return { isError: false };
    }
    async request() {
      return { isError: false };
    }
    async openLink() {}
  }

  const context = {
    console,
    Math,
    Date,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Map,
    Set,
    RegExp,
    JSON,
    Error,
    Promise,
    URL,
    encodeURIComponent,
    decodeURIComponent,
    parseInt,
    parseFloat,
    isNaN,
    isFinite,
    window: win,
    document: doc,
    CSS: {
      escape: (s) => String(s).replace(/([^a-zA-Z0-9_-])/g, "\\$1"),
    },
    navigator: {
      clipboard: {
        async writeText(txt) {
          clipboardWrites.push(txt);
        },
      },
    },
    __EXT_APPS: {
      App: MockApp,
      applyDocumentTheme: () => {},
      applyHostStyleVariables: () => {},
      McpUiOpenLinkResultSchema: {},
    },
    setTimeout(fn, ms) {
      const h = globalThis.setTimeout(() => {
        timers.delete(h);
        fn();
      }, ms);
      if (typeof h.unref === "function") h.unref();
      timers.add(h);
      return h;
    },
    clearTimeout(h) {
      timers.delete(h);
      globalThis.clearTimeout(h);
    },
    setInterval(fn, ms) {
      const h = globalThis.setInterval(fn, ms);
      if (typeof h.unref === "function") h.unref();
      intervals.add(h);
      return h;
    },
    clearInterval(h) {
      intervals.delete(h);
      globalThis.clearInterval(h);
    },
    requestAnimationFrame(fn) {
      const id = rafSeq++;
      rafQueue.set(id, fn);
      return id;
    },
    cancelAnimationFrame(id) {
      rafQueue.delete(id);
    },
  };

  vm.createContext(context);
  const bundle =
    JS_MODULES.map((m) => fs.readFileSync(path.join(ROOT, "ui", "js", m), "utf8")).join("\n\n") +
    "\n;globalThis.__TEST_EXPORTS = { state, app, renderAll, renderLedger, renderTimeline, renderVirtualSlice, setTimelineZoom, panTimelineBy, resetTimelineZoom, selectRow, scrollRowIntoView, runExport, getVisibleRows, findVirtualIndexAtY };";
  vm.runInContext(bundle, context, { filename: "trajectory-bundle.js" });

  function flushRaf() {
    const entries = [...rafQueue.entries()];
    rafQueue.clear();
    for (const [, fn] of entries) fn();
  }

  function cleanup() {
    for (const h of timers) globalThis.clearTimeout(h);
    for (const h of intervals) globalThis.clearInterval(h);
    timers.clear();
    intervals.clear();
    rafQueue.clear();
  }

  async function settle() {
    for (let i = 0; i < 12; i++) {
      await Promise.resolve();
    }
    flushRaf();
  }

  return {
    doc,
    win,
    ctx: context,
    api: context.__TEST_EXPORTS,
    toolCalls,
    downloadCalls,
    clipboardWrites,
    flushRaf,
    settle,
    cleanup,
  };
}

function makeLargeTrajectory(cid, count) {
  const rows = [];
  const spans = [];
  const baseTs = 1796800000;
  for (let i = 0; i < count; i++) {
    const turn = Math.floor(i / 10) + 1;
    const isUser = i % 10 === 0;
    const isErr = i > 0 && i % 250 === 0;
    const kind = isUser ? "user" : i % 10 === 9 ? "assistant" : "tool";
    const id = `${cid}:${i}`;
    rows.push({
      id,
      conversation_id: cid,
      step_index: i,
      turn,
      turn_start: isUser,
      kind,
      badge: kind.toUpperCase(),
      status: isErr ? "ERROR" : "DONE",
      is_error: isErr,
      tool_name: kind === "tool" ? (isErr ? "run_command" : "read_file") : null,
      args_preview: kind === "tool" ? `src/file_${i}.py` : "",
      result_preview: isErr ? "exit 1 boom" : "ok",
      text: isUser ? `User prompt ${turn}` : kind === "assistant" ? `Answer ${turn}` : "",
      duration_s: 0.4,
      start_ts: baseTs + i * 2,
      end_ts: baseTs + i * 2 + 0.4,
      created_at: "2026-12-10T10:00:00Z",
    });
    spans.push({
      row_id: id,
      step_index: i,
      turn,
      turn_start: isUser,
      kind,
      lane: isUser ? 0 : kind === "assistant" ? 1 : 2,
      is_error: isErr,
      label: kind === "tool" ? "read_file" : kind,
      duration_s: 0.4,
      start_ts: baseTs + i * 2,
      end_ts: baseTs + i * 2 + 0.4,
    });
  }
  return {
    conversation_id: cid,
    title: "Huge 2000-step session",
    source: "app",
    is_live: false,
    errors_count: rows.filter((r) => r.is_error).length,
    rows,
    spans,
    turns: [{ turn: 1, prompt: "User prompt 1", steps: 10, tools: 8, errors: 0, duration_s: 4 }],
    token_summary: {
      total_tokens: 12000,
      input_tokens: 8000,
      cache_read_tokens: 4000,
      output_tokens: 1200,
      cache_hit_pct: 33,
      context_current_tokens: 12000,
      context_window_max: 200000,
      context_pct: 6,
    },
    tool_stats: [{ name: "read_file", count: 1600, total_s: 640, avg_s: 0.4, errors: 0 }],
    session_start_ts: baseTs,
    session_end_ts: baseTs + count * 2,
  };
}

const TESTS = [];
function test(name, fn) {
  TESTS.push({ name, fn });
}

test("1. Virtualized ledger handles 2,000 rows without DOM explosion and scrolls cleanly", async () => {
  const cid = "11111111-1111-4111-8111-111111111111";
  const traj = makeLargeTrajectory(cid, 2000);
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({
        structuredContent: {
          sources_available: ["app"],
          sessions: [{ conversation_id: cid, title: traj.title, source: "app" }],
        },
      }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "v1" } }),
      app_get_step_detail: ({ step_index }) => ({
        structuredContent: { found: true, status: "DONE", content: `Detail for #${step_index}` },
      }),
    },
  });
  try {
    await h.settle();
    assert.equal(h.api.state.virtualWindow?.active, true, "virtualWindow should activate for 2000 rows");
    const tbody = h.doc.getElementById("ledger-body");
    const initialRows = tbody.querySelectorAll("tr.ledger-row");
    const initialSpacers = tbody.querySelectorAll("tr.virt-spacer");
    assert.ok(initialRows.length > 15 && initialRows.length < 80, `Expected <80 mounted rows, got ${initialRows.length}`);
    assert.equal(initialSpacers.length, 1, "At top, only bottom spacer should be mounted");

    const writesBeforeEdgeScroll = tbody._innerHTMLWrites;
    const pane = h.doc.getElementById("table-pane");
    pane.scrollTop = 2;
    pane.dispatchEvent({ type: "scroll" });
    h.flushRaf();
    assert.equal(tbody._innerHTMLWrites, writesBeforeEdgeScroll, "Edge scroll at top should not thrash innerHTML");

    pane.scrollTop = 45000;
    pane.dispatchEvent({ type: "scroll" });
    h.flushRaf();
    const deepRows = tbody.querySelectorAll("tr.ledger-row");
    const deepSpacers = tbody.querySelectorAll("tr.virt-spacer");
    assert.equal(deepSpacers.length, 2, "Mid-list must have top and bottom virtual spacers");
    assert.ok(deepRows.length < 90, `Deep slice must stay small, got ${deepRows.length}`);
    assert.ok(
      deepRows.some((r) => r.dataset.rowId === `${cid}:1500`),
      "Row 1500 should be mounted after scrolling to 45000px"
    );

    h.api.selectRow(`${cid}:50`, cid, 50, true, false);
    await h.settle();
    const row50 = tbody.querySelector(`tr.ledger-row[data-row-id="${cid}:50"]`);
    assert.ok(row50, "Off-screen selected row #50 should be mounted");
    assert.equal(row50.classList.contains("is-selected"), true);
    assert.equal(h.doc.getElementById("inspector-pane").hidden, false);
  } finally {
    h.cleanup();
  }
});

test("2. Real-time timeline zoom around cursor, span culling, pan across 3-day gap, and reset", async () => {
  const cid = "22222222-2222-4222-8222-222222222222";
  const t0 = 1796800000;
  const threeDays = 3 * 86400;
  const rows = [
    { id: `${cid}:0`, conversation_id: cid, step_index: 0, turn: 1, turn_start: true, kind: "user", badge: "USER", status: "DONE", is_error: false, text: "Day 1", duration_s: 1, start_ts: t0, end_ts: t0 + 1 },
    { id: `${cid}:1`, conversation_id: cid, step_index: 1, turn: 1, turn_start: false, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file", duration_s: 10, start_ts: t0 + 2, end_ts: t0 + 12 },
    { id: `${cid}:2`, conversation_id: cid, step_index: 2, turn: 2, turn_start: true, kind: "user", badge: "USER", status: "DONE", is_error: false, text: "Day 4", duration_s: 1, start_ts: t0 + threeDays, end_ts: t0 + threeDays + 1 },
    { id: `${cid}:3`, conversation_id: cid, step_index: 3, turn: 2, turn_start: false, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "edit_file", duration_s: 20, start_ts: t0 + threeDays + 2, end_ts: t0 + threeDays + 22 },
  ];
  const spans = rows.map((r) => ({
    row_id: r.id,
    step_index: r.step_index,
    turn: r.turn,
    turn_start: r.turn_start,
    kind: r.kind,
    lane: r.kind === "user" ? 0 : 2,
    is_error: false,
    label: r.tool_name || r.kind,
    duration_s: r.duration_s,
    start_ts: r.start_ts,
    end_ts: r.end_ts,
  }));
  const traj = {
    conversation_id: cid,
    title: "3-day session",
    source: "app",
    is_live: false,
    errors_count: 0,
    rows,
    spans,
    turns: [{ turn: 1, prompt: "Day 1", steps: 2, tools: 1, errors: 0, duration_s: 12 }],
    session_start_ts: t0,
    session_end_ts: t0 + threeDays + 22,
  };
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: traj.title, source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "v1" } }),
    },
  });
  try {
    await h.settle();
    assert.equal(h.doc.getElementById("timeline-zoom").hidden, true);

    h.doc.getElementById("btn-timeline-mode").dispatchEvent({ type: "click" });
    assert.equal(h.api.state.timelineMode, "realtime");
    assert.equal(h.doc.getElementById("timeline-zoom").hidden, false);
    assert.equal(h.doc.getElementById("btn-zoom-reset").textContent, "1×");
    assert.equal(h.doc.getElementById("btn-zoom-out").disabled, true);

    h.api.setTimelineZoom(500, 0);
    assert.equal(h.api.state.timelineZoom, 500);
    assert.equal(h.api.state.timelinePan, 0, "Zooming at anchor 0 must keep pan pinned at 0");
    assert.equal(h.doc.getElementById("btn-zoom-reset").textContent, "500×");
    assert.equal(h.doc.getElementById("btn-zoom-out").disabled, false);

    const lanes = h.doc.getElementById("timeline-lanes");
    const day1Spans = lanes.querySelectorAll(".tl-span").map((s) => s.dataset.rowId);
    assert.ok(day1Spans.includes(`${cid}:0`) && day1Spans.includes(`${cid}:1`), "Day 1 spans visible");
    assert.ok(!day1Spans.includes(`${cid}:3`), "Day 4 span must be culled when zoomed on Day 1");

    h.api.panTimelineBy(500);
    assert.ok(h.api.state.timelinePan > 0.99, "Pan must clamp to maxPan near right edge");
    const day4Spans = lanes.querySelectorAll(".tl-span").map((s) => s.dataset.rowId);
    assert.ok(day4Spans.includes(`${cid}:3`), "Day 4 span visible after panning right");
    assert.ok(!day4Spans.includes(`${cid}:0`), "Day 1 span culled after panning right");

    h.api.setTimelineZoom(5000, 1);
    const tickLabels = h.doc.getElementById("timeline-axis").querySelectorAll(".tl-tick").map((el) => el.textContent);
    assert.ok(tickLabels.length >= 2, `Expected multiple ticks at 5000x, got ${tickLabels.length}`);
    assert.equal(new Set(tickLabels).size, tickLabels.length, `Zoomed ticks >1h must be distinct, got ${JSON.stringify(tickLabels)}`);
    assert.ok(tickLabels.some((lbl) => /7[12]h\d{2}m\d{2}s/.test(lbl)), `Expected HHhMMmSSs tick, got ${JSON.stringify(tickLabels)}`);

    h.api.setTimelineZoom(500, 0);
    h.api.state.timelinePan = 0;
    h.api.renderTimeline();
    const track = h.doc.getElementById("timeline-track");
    track.dispatchEvent({ type: "pointerdown", button: 0, pointerId: 10, clientX: 100, clientY: 50, shiftKey: false, target: track });
    track.dispatchEvent({ type: "pointermove", buttons: 1, pointerId: 10, clientX: 600, clientY: 50, shiftKey: false, target: track });
    h.flushRaf();
    track.dispatchEvent({ type: "pointerup", button: 0, pointerId: 10, clientX: 600, clientY: 50, shiftKey: false, target: track });
    assert.equal(h.api.getVisibleRows().length, 2, "Day 1 range should filter to 2/4 rows");
    assert.equal(h.doc.getElementById("btn-clear-range").hidden, false);
    assert.ok(h.doc.getElementById("range-label").textContent.includes("0s–"), "Real-time range label should show time offsets");

    h.doc.getElementById("btn-zoom-reset").dispatchEvent({ type: "click" });
    assert.equal(h.api.state.timelineZoom, 1);
    assert.equal(h.api.state.timelinePan, 0);
    assert.equal(h.doc.getElementById("btn-clear-range").hidden, false, "Range clear button must NOT vanish when zooming out to 1x");
    assert.equal(h.api.getVisibleRows().length, 2, "Visible rows must stay synchronized at 2 after zooming out");

    track.dispatchEvent({ type: "dblclick" });
    assert.equal(h.api.getVisibleRows().length, 4, "dblclick clears active range first");
    h.api.setTimelineZoom(500, 0);
    track.dispatchEvent({ type: "wheel", deltaY: 100, deltaX: 0, clientX: 600, shiftKey: false });
    assert.ok(h.api.state.timelineZoom < 500, "Wheel down should zoom out");
    track.dispatchEvent({ type: "dblclick" });
    assert.equal(h.api.state.timelineZoom, 1);
    assert.equal(h.api.state.timelinePan, 0);
    assert.equal(h.doc.getElementById("btn-zoom-reset").textContent, "1×");
  } finally {
    h.cleanup();
  }
});

test("3. Timeline phantom drag guard ignores mouse movement when button was released outside iframe", async () => {
  const cid = "33333333-3333-4333-8333-333333333333";
  const traj = makeLargeTrajectory(cid, 12);
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "v1" } }),
    },
  });
  try {
    await h.settle();
    const track = h.doc.getElementById("timeline-track");
    track.dispatchEvent({ type: "pointerdown", button: 0, pointerId: 1, clientX: 200, clientY: 50, shiftKey: false, target: track });
    assert.ok(h.api.state.pointerDown !== null);
    track.dispatchEvent({ type: "pointermove", buttons: 0, pointerId: 1, clientX: 700, clientY: 50, target: track });
    assert.equal(h.api.state.pointerDown, null, "pointerDown must reset when buttons === 0");
    assert.equal(h.api.state.dragging, false, "Must NOT enter dragging state");
    assert.equal(h.api.state.rangeStart, null, "Must NOT create a phantom range selection");
  } finally {
    h.cleanup();
  }
});

test("4. Fast wide-layout selection toggles DOM classes in place without rebuilding tbody", async () => {
  const cid = "44444444-4444-4444-8444-444444444444";
  const traj = makeLargeTrajectory(cid, 15);
  const h = createHarness({
    innerWidth: 1280,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "v1" } }),
      app_get_step_detail: ({ step_index }) => ({ structuredContent: { found: true, status: "DONE", content: `Step ${step_index}` } }),
    },
  });
  try {
    await h.settle();
    const tbody = h.doc.getElementById("ledger-body");
    const writesBefore = tbody._innerHTMLWrites;

    const tr2 = tbody.querySelector(`tr.ledger-row[data-row-id="${cid}:2"]`);
    assert.ok(tr2);
    tr2.dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(tbody._innerHTMLWrites, writesBefore, "Selecting a row in wide layout must NOT rewrite tbody.innerHTML");
    assert.equal(tr2.classList.contains("is-selected"), true);
    const sp2 = h.doc.getElementById("timeline-lanes").querySelector(`.tl-span[data-row-id="${cid}:2"]`);
    assert.equal(sp2.dataset.current, "true");

    const tr5 = tbody.querySelector(`tr.ledger-row[data-row-id="${cid}:5"]`);
    tr5.dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(tbody._innerHTMLWrites, writesBefore, "Switching selected row must still avoid rebuilding tbody");
    assert.equal(tr2.classList.contains("is-selected"), false);
    assert.equal(tr5.classList.contains("is-selected"), true);
    assert.equal(sp2.dataset.current, "false");
  } finally {
    h.cleanup();
  }
});

test("5. Subagent rows respect active errorsOnly and toolFilter filters", async () => {
  const cid = "55555555-5555-4555-8555-555555555555";
  const subCid = "66666666-6666-4666-8666-666666666666";
  const mainTraj = {
    conversation_id: cid,
    title: "Parent",
    source: "app",
    is_live: false,
    errors_count: 1,
    rows: [
      {
        id: `${cid}:0`,
        conversation_id: cid,
        step_index: 0,
        turn: 1,
        turn_start: true,
        kind: "subtool",
        badge: "SUB-TOOL",
        status: "DONE",
        is_error: true,
        tool_name: "research",
        orchestration_tool: "invoke_subagent",
        subagents: [{ conversation_id: subCid, role: "Scout", type_name: "research", steps_count: 2 }],
      },
    ],
    spans: [{ row_id: `${cid}:0`, step_index: 0, turn: 1, turn_start: true, kind: "subtool", lane: 2, is_error: true, duration_s: 2 }],
    turns: [{ turn: 1, prompt: "Go", steps: 1, tools: 0, subcalls: 1, errors: 1, duration_s: 2 }],
  };
  const subTraj = {
    conversation_id: subCid,
    title: "Scout",
    rows: [
      { id: `${subCid}:0`, conversation_id: subCid, step_index: 0, turn: 1, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file", args_preview: "ok.py" },
      { id: `${subCid}:1`, conversation_id: subCid, step_index: 1, turn: 1, kind: "tool", badge: "TOOL", status: "ERROR", is_error: true, tool_name: "run_command", args_preview: "fail" },
    ],
    spans: [],
    turns: [],
  };
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "Parent", source: "app" }] } }),
      app_get_trajectory: ({ conversation_id }) => ({
        structuredContent: { trajectory: conversation_id === subCid ? subTraj : mainTraj, etag: "e1" },
      }),
    },
  });
  try {
    await h.settle();
    const subChev = h.doc.getElementById("ledger-body").querySelector("[data-toggle-sub]");
    assert.ok(subChev, "Subagent chevron should render");
    subChev.dispatchEvent({ type: "click" });
    await h.settle();

    let rendered = h.doc.getElementById("ledger-body").querySelectorAll("tr.sub-child-row");
    assert.equal(rendered.length, 2, "Both subagent rows visible when unfiltered");

    h.doc.getElementById("btn-errors").dispatchEvent({ type: "click" });
    rendered = h.doc.getElementById("ledger-body").querySelectorAll("tr.sub-child-row");
    assert.equal(rendered.length, 1, "errorsOnly must filter subagent child rows");
    assert.equal(rendered[0].dataset.rowId, `${subCid}:1`);
  } finally {
    h.cleanup();
  }
});

test("6. Session <select> prepends missing open session instead of snapping to session #1", async () => {
  const otherCid = "77777777-7777-4777-8777-777777777777";
  const listedCid = "88888888-8888-4888-8888-888888888888";
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({
        structuredContent: {
          sources_available: ["app"],
          sessions: [{ conversation_id: listedCid, title: "Recent Session", source: "app" }],
        },
      }),
      app_get_trajectory: () => ({
        structuredContent: {
          trajectory: {
            conversation_id: otherCid,
            title: "Archived Session #99",
            source: "app",
            rows: [],
            spans: [],
            turns: [],
          },
          etag: "e1",
        },
      }),
    },
  });
  try {
    await h.settle();
    const sel = h.doc.getElementById("session-select");
    const opts = sel.querySelectorAll("option");
    assert.equal(opts.length, 2, "Fallback option + listed session must both exist");
    assert.equal(opts[0].getAttribute("value"), otherCid);
    assert.equal(opts[0].hasAttribute("selected"), true);
    assert.equal(sel.value, otherCid);
    assert.ok(opts[0].textContent.includes("Archived Session #99"));
  } finally {
    h.cleanup();
  }
});

test("7. Secrets mode forces export redaction ON, and export distinguishes server error vs cancel vs clipboard fallback", async () => {
  const cid = "99999999-9999-4999-8999-999999999999";
  const traj = makeLargeTrajectory(cid, 5);
  let exportBehavior = "server_error";
  const h = createHarness({
    hostCapabilities: { downloadFile: true },
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "e1" } }),
      app_export_trajectory: () => {
        if (exportBehavior === "server_error") {
          return { isError: true, content: [{ type: "text", text: "backend boom" }] };
        }
        return {
          structuredContent: {
            filename: "trace.md",
            mime_type: "text/markdown",
            content: "# Trace",
            redacted_count: 0,
          },
        };
      },
    },
    downloadFileHandler: async () => {
      if (exportBehavior === "host_cancel") return { isError: true };
      return { isError: false };
    },
  });
  try {
    await h.settle();
    const chk = h.doc.getElementById("chk-export-redact");
    chk.checked = false;
    h.doc.getElementById("btn-mask-secrets").dispatchEvent({ type: "click" });
    assert.equal(h.api.state.maskSecrets, true);
    assert.equal(chk.checked, true, "Turning Secrets mode ON must force export redaction ON");
    assert.equal(h.api.state.trajectory, null, "Trajectory must clear immediately while masked data reloads");
    assert.equal(h.api.state.listing, null, "Session listing titles must clear immediately while masked sessions reload");
    await h.settle();
    assert.ok(h.api.state.trajectory, "Masked trajectory reloaded");

    exportBehavior = "server_error";
    await h.api.runExport("full", "download");
    assert.ok(h.doc.getElementById("toast-text").textContent.includes("Export failed"), "Server error must show Export failed");

    exportBehavior = "host_cancel";
    await h.api.runExport("full", "download");
    assert.ok(h.doc.getElementById("toast-text").textContent.includes("cancelled"), "Host cancel must show Export cancelled");

    exportBehavior = "ok";
    h.doc.getElementById("exp-md-copy").dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.clipboardWrites[0], "# Trace");
    assert.ok(h.doc.getElementById("toast-text").textContent.includes("Markdown copied"), "Copy as Markdown must copy directly to clipboard");
  } finally {
    h.cleanup();
  }

  const hDisk = createHarness({
    hostCapabilities: null,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "e1" } }),
      app_export_trajectory: ({ save_to_disk }) => {
        assert.equal(save_to_disk, true);
        return { structuredContent: { saved: true, filename: "trajectory-s.md", path: "/home/user/Téléchargements/trajectory-s.md", redacted_count: 1 } };
      },
    },
  });
  try {
    await hDisk.settle();
    hDisk.doc.getElementById("exp-md-full").dispatchEvent({ type: "click" });
    await hDisk.settle();
    assert.ok(hDisk.doc.getElementById("toast-text").textContent.includes("trajectory-s.md"), "Default download saves directly to disk when hostCapabilities.downloadFile is absent");
  } finally {
    hDisk.cleanup();
  }

  const h2 = createHarness({
    hostCapabilities: null,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "e1" } }),
      app_export_trajectory: ({ save_to_disk }) => {
        if (save_to_disk) return { isError: true, content: [{ type: "text", text: "Disk export disabled" }] };
        return { structuredContent: { filename: "trace.md", content: "# Clipboard Trace", redacted_count: 0 } };
      },
    },
  });
  try {
    await h2.settle();
    await h2.api.runExport("summary", "download");
    assert.equal(h2.clipboardWrites.length, 1);
    assert.equal(h2.clipboardWrites[0], "# Clipboard Trace");
    assert.ok(h2.doc.getElementById("toast-text").textContent.includes("clipboard"));
  } finally {
    h2.cleanup();
  }
});

test("8. Narrow layout renders inline detail row in virtualized session and supports inline copy", async () => {
  const cid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
  const traj = makeLargeTrajectory(cid, 250);
  const h = createHarness({
    innerWidth: 600,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "e1" } }),
      app_get_step_detail: () => ({ structuredContent: { found: true, status: "DONE", content: "Inline secret-safe output" } }),
    },
  });
  try {
    await h.settle();
    assert.equal(h.api.state.virtualWindow?.active, true, "Narrow layout 250-row session should virtualize");
    const tbody = h.doc.getElementById("ledger-body");
    const tr1 = tbody.querySelector(`tr.ledger-row[data-row-id="${cid}:1"]`);
    tr1.dispatchEvent({ type: "click" });
    await h.settle();

    assert.equal(h.doc.getElementById("inspector-pane").hidden, true, "Side inspector must stay hidden in narrow layout");
    const inlineRow = tbody.querySelector("tr.inline-detail-row");
    assert.ok(inlineRow, "Inline detail row must render in narrow virtualized layout");
    const copyBtn = inlineRow.querySelector("[data-copy-inline]");
    assert.ok(copyBtn, "Inline copy button must exist");
    copyBtn.dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.clipboardWrites[0], "Inline secret-safe output");
  } finally {
    h.cleanup();
  }
});

test("9. Real-time timeline keyboard (+/-/0), Shift+drag pan, and zoomed range selection", async () => {
  const cid = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
  const traj = makeLargeTrajectory(cid, 30);
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "s", source: "app" }] } }),
      app_get_trajectory: () => ({ structuredContent: { trajectory: traj, etag: "e1" } }),
    },
  });
  try {
    await h.settle();
    h.doc.getElementById("btn-timeline-mode").dispatchEvent({ type: "click" });
    assert.equal(h.api.state.timelineMode, "realtime");
    const track = h.doc.getElementById("timeline-track");

    track.dispatchEvent({ type: "keydown", key: "+", altKey: false });
    track.dispatchEvent({ type: "keydown", key: "+", altKey: false });
    const zoomed = h.api.state.timelineZoom;
    assert.ok(zoomed > 3, `Expected zoom > 3 after two '+', got ${zoomed}`);

    const panBefore = h.api.state.timelinePan;
    track.dispatchEvent({ type: "pointerdown", button: 0, pointerId: 2, clientX: 600, clientY: 50, shiftKey: true, target: track });
    track.dispatchEvent({ type: "pointermove", buttons: 1, pointerId: 2, clientX: 400, clientY: 50, shiftKey: true, target: track });
    h.flushRaf();
    track.dispatchEvent({ type: "pointerup", button: 0, pointerId: 2, clientX: 400, clientY: 50, shiftKey: true, target: track });
    assert.ok(h.api.state.timelinePan > panBefore, "Dragging left with Shift must pan forward in time");

    track.dispatchEvent({ type: "pointerdown", button: 0, pointerId: 3, clientX: 300, clientY: 50, shiftKey: false, target: track });
    track.dispatchEvent({ type: "pointermove", buttons: 1, pointerId: 3, clientX: 700, clientY: 50, shiftKey: false, target: track });
    h.flushRaf();
    track.dispatchEvent({ type: "pointerup", button: 0, pointerId: 3, clientX: 700, clientY: 50, shiftKey: false, target: track });
    assert.ok(h.api.state.rangeStart !== null && h.api.state.rangeEnd !== null, "Zoomed drag should set range");
    const vis = h.api.getVisibleRows();
    assert.ok(vis.length > 0 && vis.length < 30, `Zoomed range should filter rows, got ${vis.length}/30`);

    const firstSpan = h.doc.getElementById("timeline-lanes").querySelector(".tl-span");
    h.doc.elementFromPoint = () => firstSpan;
    const midEv = { type: "pointerdown", button: 1, pointerId: 4, clientX: 500, clientY: 50, shiftKey: false, target: firstSpan };
    const midNotPrevented = track.dispatchEvent(midEv);
    assert.equal(midNotPrevented, false, "Middle-click on track must preventDefault() to avoid browser autoscroll");
    track.dispatchEvent({ type: "pointerup", button: 1, pointerId: 4, clientX: 500, clientY: 50, shiftKey: false, target: firstSpan });
    assert.equal(h.api.state.selectedRowId, null, "Middle-click pan gesture without drag must NOT select a span");

    track.dispatchEvent({ type: "keydown", key: "0", altKey: false });
    assert.equal(h.api.state.timelineZoom, 1);
    assert.equal(h.api.state.timelinePan, 0);
  } finally {
    h.cleanup();
  }
});

test("10. Follow button survives smooth-scroll frames, session switch resets scrollTop, and empty filter hides viewport", async () => {
  const cid1 = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
  const cid2 = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";
  const traj1 = makeLargeTrajectory(cid1, 500);
  const traj2 = makeLargeTrajectory(cid2, 500);
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({
        structuredContent: {
          sources_available: ["app"],
          sessions: [
            { conversation_id: cid1, title: "S1", source: "app" },
            { conversation_id: cid2, title: "S2", source: "app" },
          ],
        },
      }),
      app_get_trajectory: ({ conversation_id }) => ({
        structuredContent: { trajectory: conversation_id === cid2 ? traj2 : traj1, etag: `e-${conversation_id || cid1}` },
      }),
    },
  });
  try {
    await h.settle();
    const pane = h.doc.getElementById("table-pane");
    pane.scrollTop = 100;
    pane.dispatchEvent({ type: "scroll", bubbles: false });
    h.flushRaf();
    assert.equal(h.api.state.autoFollow, false);

    h.doc.getElementById("btn-follow").dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.api.state.autoFollow, true, "Follow must NOT disable itself during smooth scroll frames");
    assert.equal(h.doc.getElementById("btn-follow").getAttribute("aria-pressed"), "true");

    pane.scrollTop = 9000;
    const sel = h.doc.getElementById("session-select");
    sel.value = cid2;
    sel.dispatchEvent({ type: "change" });
    await h.settle();
    assert.equal(pane.scrollTop, 0, "Switching sessions must reset table-pane scrollTop to 0");

    const vp = h.doc.getElementById("timeline-viewport");
    assert.equal(vp.hidden, false);
    const searchInp = h.doc.getElementById("search-input");
    searchInp.value = "tool:nonexistent_xyz";
    searchInp.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 90));
    await h.settle();
    assert.equal(vp.hidden, true, "#timeline-viewport must be hidden when 0 rows match filter");
  } finally {
    h.cleanup();
  }
});

test("11. Depth-2 nested subagent server search surfaces deeply nested match via ancestor_row_ids", async () => {
  const rootCid = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee";
  const l1Cid = "f1f1f1f1-f1f1-4f1f-8f1f-f1f1f1f1f1f1";
  const l2Cid = "f2f2f2f2-f2f2-4f2f-8f2f-f2f2f2f2f2f2";
  const rootTraj = {
    conversation_id: rootCid,
    title: "Root",
    source: "app",
    rows: [
      {
        id: `${rootCid}:0`,
        conversation_id: rootCid,
        step_index: 0,
        turn: 1,
        turn_start: true,
        kind: "subtool",
        badge: "SUB-TOOL",
        status: "DONE",
        is_error: false,
        tool_name: "L1",
        subagents: [{ conversation_id: l1Cid, role: "L1", type_name: "research", steps_count: 1 }],
      },
    ],
    spans: [{ row_id: `${rootCid}:0`, step_index: 0, turn: 1, turn_start: true, kind: "subtool", lane: 2, is_error: false, duration_s: 1 }],
    turns: [{ turn: 1, prompt: "Root", steps: 1, tools: 0, subcalls: 1, errors: 0, duration_s: 1 }],
  };
  const l1Traj = {
    conversation_id: l1Cid,
    title: "L1",
    rows: [
      {
        id: `${l1Cid}:0`,
        conversation_id: l1Cid,
        step_index: 0,
        turn: 1,
        kind: "subtool",
        badge: "SUB-TOOL",
        status: "DONE",
        is_error: false,
        tool_name: "L2",
        subagents: [{ conversation_id: l2Cid, role: "L2", type_name: "research", steps_count: 1 }],
      },
    ],
    spans: [],
    turns: [],
  };
  const l2Traj = {
    conversation_id: l2Cid,
    title: "L2",
    rows: [
      {
        id: `${l2Cid}:0`,
        conversation_id: l2Cid,
        step_index: 0,
        turn: 1,
        kind: "tool",
        badge: "TOOL",
        status: "ERROR",
        is_error: true,
        tool_name: "run_command",
        result_preview: "deep hidden output",
      },
    ],
    spans: [],
    turns: [],
  };
  const h = createHarness({
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: rootCid, title: "Root", source: "app" }] } }),
      app_get_trajectory: ({ conversation_id }) => ({
        structuredContent: {
          trajectory: conversation_id === l2Cid ? l2Traj : conversation_id === l1Cid ? l1Traj : rootTraj,
          etag: "e1",
        },
      }),
      app_search_trajectory: () => ({
        structuredContent: {
          query: "needle_in_l2",
          total_matches: 1,
          matches: [
            {
              row_id: `${l2Cid}:0`,
              conversation_id: l2Cid,
              step_index: 0,
              parent_row_id: `${rootCid}:0`,
              ancestor_row_ids: [`${rootCid}:0`, `${l1Cid}:0`],
              ancestor_subagent_ids: [l1Cid, l2Cid],
              field: "content",
              snippet: "…needle_in_l2…",
            },
          ],
        },
      }),
    },
  });
  try {
    await h.settle();
    const searchInp = h.doc.getElementById("search-input");
    searchInp.value = "needle_in_l2";
    searchInp.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 240));
    await h.settle();

    const tbody = h.doc.getElementById("ledger-body");
    const l2Row = tbody.querySelector(`tr.ledger-row[data-row-id="${l2Cid}:0"]`);
    assert.ok(l2Row, "Depth-2 nested subagent match must be visible in DOM after server search");
  } finally {
    h.cleanup();
  }
});

test("12. Enabling Secrets mode on a selected subagent row restores side inspector when subagent loads after step detail", async () => {
  const rootCid = "f3f3f3f3-f3f3-4f3f-8f3f-f3f3f3f3f3f3";
  const subCid = "f4f4f4f4-f4f4-4f4f-8f4f-f4f4f4f4f4f4";
  const rootTraj = {
    conversation_id: rootCid,
    title: "Parent",
    source: "app",
    rows: [
      {
        id: `${rootCid}:0`,
        conversation_id: rootCid,
        step_index: 0,
        turn: 1,
        turn_start: true,
        kind: "subtool",
        badge: "SUB-TOOL",
        status: "DONE",
        is_error: false,
        tool_name: "Scout",
        subagents: [{ conversation_id: subCid, role: "Scout", type_name: "research", steps_count: 1 }],
      },
    ],
    spans: [{ row_id: `${rootCid}:0`, step_index: 0, turn: 1, turn_start: true, kind: "subtool", lane: 2, is_error: false, duration_s: 1 }],
    turns: [{ turn: 1, prompt: "Go", steps: 1, tools: 0, subcalls: 1, errors: 0, duration_s: 1 }],
  };
  const subTraj = {
    conversation_id: subCid,
    title: "Scout",
    rows: [
      { id: `${subCid}:0`, conversation_id: subCid, step_index: 0, turn: 1, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file", args_preview: "a.py" },
    ],
    spans: [],
    turns: [],
  };
  let delaySub = false;
  const h = createHarness({
    innerWidth: 1280,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: rootCid, title: "Parent", source: "app" }] } }),
      app_get_trajectory: async ({ conversation_id }) => {
        if (conversation_id === subCid) {
          if (delaySub) await new Promise((r) => setTimeout(r, 20));
          return { structuredContent: { trajectory: subTraj, etag: "sub-e1" } };
        }
        return { structuredContent: { trajectory: rootTraj, etag: "root-e1" } };
      },
      app_get_step_detail: () => ({ structuredContent: { found: true, status: "DONE", content: "masked detail" } }),
    },
  });
  try {
    await h.settle();
    h.doc.getElementById("ledger-body").querySelector("[data-toggle-sub]").dispatchEvent({ type: "click" });
    await h.settle();
    const subRow = h.doc.getElementById("ledger-body").querySelector(`tr.ledger-row[data-row-id="${subCid}:0"]`);
    assert.ok(subRow);
    subRow.dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.doc.getElementById("inspector-pane").hidden, false);

    delaySub = true;
    h.doc.getElementById("btn-mask-secrets").dispatchEvent({ type: "click" });
    await new Promise((r) => setTimeout(r, 40));
    await h.settle();
    assert.equal(h.doc.getElementById("inspector-pane").hidden, false, "Inspector must reopen once subagent rows finish reloading");
  } finally {
    h.cleanup();
  }
});

test("13. Cache freshness pill and context gauge handle aging, compaction, overrides, and overflow", async () => {
  const cid = "f5f5f5f5-f5f5-4f5f-8f5f-f5f5f5f5f5f5";
  const nowSec = Math.floor(Date.now() / 1000);
  const traj = {
    conversation_id: cid,
    title: "Metrics",
    model: "gemini-4-neon-xhigh",
    source: "app",
    is_live: false,
    token_summary: {
      input_tokens: 100_000,
      cache_read_tokens: 900_000,
      output_tokens: 12_000,
      total_tokens: 1_012_000,
      cache_hit_pct: 90.0,
      last_model_ts: nowSec - 7200,
      last_input_tokens: 30_000,
      last_cache_read_tokens: 0,
      last_cache_hit_pct: 0.0,
      context_window_max: 512_000,
      context_limit_source: "default",
      context_compacted_pending: false,
      context_peak_tokens: 640_000,
      context_current_tokens: 640_000,
      context_pct: 125.0,
      context_series: [
        { step_index: 1, turn: 1, context_tokens: 300_000, is_checkpoint: false },
        { step_index: 2, turn: 1, context_tokens: 640_000, is_checkpoint: false },
      ],
    },
    rows: [
      { id: `${cid}:0`, conversation_id: cid, step_index: 0, turn: 1, turn_start: true, kind: "user", badge: "USER", status: "DONE", is_error: false, text: "Hi" },
    ],
    spans: [{ row_id: `${cid}:0`, step_index: 0, turn: 1, turn_start: true, kind: "user", lane: 0, is_error: false, duration_s: 0.35 }],
    turns: [{ turn: 1, prompt: "Hi", steps: 1, tools: 0, subcalls: 0, errors: 0, duration_s: 1, input_tokens: 100_000, cache_read_tokens: 900_000, output_tokens: 12_000, context_peak: 640_000 }],
  };
  const h = createHarness({
    hostLocale: "fr-FR",
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "Metrics", source: "app" }] } }),
      app_get_trajectory: ({ if_none_match }) =>
        if_none_match === "m-1"
          ? { structuredContent: { unchanged: true, is_live: false, etag: "m-1" } }
          : { structuredContent: { trajectory: traj, etag: "m-1" } },
    },
  });
  try {
    await h.settle();
    const metrics = h.doc.getElementById("tokens-metrics");
    const pill = metrics.querySelector(".cache-fresh");
    assert.ok(pill, "cache freshness pill must render");
    assert.ok(pill.classList.contains("is-cold"), "2h idle session must render cold pill");
    assert.ok(pill.textContent.includes("froid") && pill.textContent.includes("2h"), `unexpected pill text: ${pill.textContent}`);
    const stat = metrics.querySelector("[data-cache-stat]");
    assert.ok(stat.title.includes("0%") && stat.title.includes("90%"), "cache tooltip must distinguish cumulative vs last call");

    const ctxLabel = h.doc.getElementById("ctx-label");
    assert.ok(ctxLabel.textContent.includes("640.0k / 512.0k (125%)"), `unexpected ctx label: ${ctxLabel.textContent}`);
    const fill = h.doc.getElementById("ctx-fill");
    assert.equal(fill.style.width, "100%", "progress fill must clamp at 100%");
    assert.ok(fill.classList.contains("crit"), "overflow context must mark crit");
    const gauge = h.doc.getElementById("context-gauge");
    assert.ok(gauge.title.includes("AGY_CLI_AUTO_COMPACT_OVERRIDE"), "default tooltip must mention override env var");

    h.api.state.trajectory.token_summary.last_model_ts = Math.floor(Date.now() / 1000) - 25;
    h.win.dispatchEvent({ type: "focus" });
    await h.settle();
    assert.ok(pill.classList.contains("is-warm"), "focus + unchanged poll must refresh pill to warm");
    assert.ok(!pill.classList.contains("is-cold"), "cold class must be cleared when warm");

    h.api.state.trajectory.token_summary.context_compacted_pending = true;
    h.api.state.trajectory.token_summary.context_window_max = 800_000;
    h.api.state.trajectory.token_summary.context_limit_source = "AGY_CLI_AUTO_COMPACT_OVERRIDE";
    h.api.state.trajectory.token_summary.context_pct = 80.0;
    h.api.renderAll();
    const pill2 = h.doc.getElementById("tokens-metrics").querySelector(".cache-fresh");
    assert.ok(pill2.classList.contains("is-compacted"), "compacted pending must render compacted pill");
    assert.ok(h.doc.getElementById("ctx-label").textContent.includes("~640.0k / 800.0k (80%)"), "compacted label must prefix with ~");
    assert.ok(h.doc.getElementById("context-gauge").title.includes("Compacté"), "compacted tooltip note expected");
  } finally {
    h.cleanup();
  }
});

test("14. Audit fixes: pending_stale clears banner, interrupted drag restores range, jumpError syncs Turns, no double arrow, full chain autoExpand", async () => {
  const cid = "f6f6f6f6-f6f6-4f6f-8f6f-f6f6f6f6f6f6";
  const subA = "f7f7f7f7-f7f7-4f7f-8f7f-f7f7f7f7f7f7";
  const subB = "f8f8f8f8-f8f8-4f8f-8f8f-f8f8f8f8f8f8";
  const subL1 = "f9f9f9f9-f9f9-4f9f-8f9f-f9f9f9f9f9f9";
  const subL2 = "fafafafa-fafa-4faf-8faf-fafafafafafa";
  const traj = {
    conversation_id: cid,
    title: "Audit",
    source: "app",
    is_live: false,
    pending_action: { step_index: 1, tool_name: "run_command", needs_user: true },
    errors_count: 1,
    rows: [
      { id: `${cid}:0`, conversation_id: cid, step_index: 0, turn: 1, turn_start: true, kind: "user", badge: "USER", status: "DONE", is_error: false, text: "Go" },
      { id: `${cid}:1`, conversation_id: cid, step_index: 1, turn: 1, turn_start: false, kind: "tool", badge: "TOOL", status: "DONE", is_error: true, tool_name: "run_command", result_preview: "err", file_uri: "file:///tmp/test.txt" },
      {
        id: `${cid}:2`,
        conversation_id: cid,
        step_index: 2,
        turn: 1,
        turn_start: false,
        kind: "subtool",
        badge: "SUB-TOOL",
        status: "DONE",
        is_error: false,
        tool_name: "research",
        subagents: [
          { conversation_id: subA, role: "A", type_name: "research", steps_count: 1 },
          { conversation_id: subB, role: "B", type_name: "research", steps_count: 1 },
          { conversation_id: subL1, role: "L1", type_name: "research", steps_count: 1 },
        ],
      },
    ],
    spans: [
      { row_id: `${cid}:0`, step_index: 0, turn: 1, turn_start: true, kind: "user", lane: 0, is_error: false, start_ts: 1796800000, end_ts: 1796800001, duration_s: 1 },
      { row_id: `${cid}:1`, step_index: 1, turn: 1, turn_start: false, kind: "tool", lane: 2, is_error: true, start_ts: 1796800001, end_ts: 1796800003, duration_s: 2 },
      { row_id: `${cid}:2`, step_index: 2, turn: 1, turn_start: false, kind: "subtool", lane: 2, is_error: false, start_ts: 1796800003, end_ts: 1796800005, duration_s: 2 },
    ],
    turns: [{ turn: 1, prompt: "Go", steps: 3, tools: 1, subcalls: 1, errors: 1, duration_s: 5 }],
  };
  const h = createHarness({
    innerWidth: 640,
    toolHandlers: {
      app_list_sessions: () => ({ structuredContent: { sources_available: ["app"], sessions: [{ conversation_id: cid, title: "Audit", source: "app" }] } }),
      app_get_trajectory: ({ conversation_id, if_none_match }) => {
        if (conversation_id === subA) return { structuredContent: { trajectory: { conversation_id: subA, rows: [{ id: `${subA}:0`, conversation_id: subA, step_index: 0, turn: 1, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file" }], spans: [], turns: [] }, etag: "sa" } };
        if (conversation_id === subB) return { structuredContent: { trajectory: { conversation_id: subB, rows: [{ id: `${subB}:0`, conversation_id: subB, step_index: 0, turn: 1, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file" }], spans: [], turns: [] }, etag: "sb" } };
        if (conversation_id === subL1) {
          return {
            structuredContent: {
              trajectory: {
                conversation_id: subL1,
                rows: [{ id: `${subL1}:0`, conversation_id: subL1, step_index: 0, turn: 1, kind: "subtool", badge: "SUB-TOOL", status: "DONE", is_error: false, tool_name: "research", subagents: [{ conversation_id: subL2, role: "L2", type_name: "research", steps_count: 1 }] }],
                spans: [],
                turns: [],
              },
              etag: "sl1",
            },
          };
        }
        if (conversation_id === subL2) return { structuredContent: { trajectory: { conversation_id: subL2, rows: [{ id: `${subL2}:0`, conversation_id: subL2, step_index: 0, turn: 1, kind: "tool", badge: "TOOL", status: "DONE", is_error: false, tool_name: "read_file", result_preview: "deep" }], spans: [], turns: [] }, etag: "sl2" } };
        if (if_none_match === "a-1") return { structuredContent: { unchanged: true, is_live: false, pending_stale: true, etag: "a-1" } };
        return { structuredContent: { trajectory: traj, etag: "a-1" } };
      },
      app_get_step_detail: () => ({ structuredContent: { found: true, status: "DONE", content: "err", file_uri: "file:///tmp/test.txt", file_name: "" } }),
      app_search_trajectory: () => ({
        structuredContent: {
          query: "deep",
          total_matches: 3,
          matches: [
            { row_id: `${subA}:0`, conversation_id: subA, step_index: 0, parent_row_id: `${cid}:2`, ancestor_row_ids: [`${cid}:2`], ancestor_subagent_ids: [subA], field: "content", snippet: "deep" },
            { row_id: `${subB}:0`, conversation_id: subB, step_index: 0, parent_row_id: `${cid}:2`, ancestor_row_ids: [`${cid}:2`], ancestor_subagent_ids: [subB], field: "content", snippet: "deep" },
            { row_id: `${subL2}:0`, conversation_id: subL2, step_index: 0, parent_row_id: `${cid}:2`, ancestor_row_ids: [`${cid}:2`, `${subL1}:0`], ancestor_subagent_ids: [subL1, subL2], field: "content", snippet: "deep" },
          ],
        },
      }),
    },
  });
  try {
    await h.settle();
    assert.equal(h.doc.getElementById("pending-banner").hidden, false);
    h.win.dispatchEvent({ type: "focus" });
    await h.settle();
    assert.equal(h.doc.getElementById("pending-banner").hidden, true, "pending_stale on unchanged poll must hide pending banner");

    const track = h.doc.getElementById("timeline-track");
    track._rect = { left: 0, top: 0, width: 400, height: 50, right: 400, bottom: 50 };
    track.dispatchEvent({ type: "pointerdown", button: 0, pointerId: 1, clientX: 40, clientY: 10 });
    track.dispatchEvent({ type: "pointermove", buttons: 1, pointerId: 1, clientX: 200, clientY: 10 });
    h.flushRaf();
    assert.equal(h.api.state.dragging, true);
    assert.notEqual(h.api.state.rangeStart, null);
    track.dispatchEvent({ type: "pointermove", buttons: 0, pointerId: 1, clientX: 220, clientY: 10 });
    assert.equal(h.api.state.dragging, false);
    assert.equal(h.api.state.rangeStart, null, "interrupted drag must restore previous rangeStart");
    assert.equal(h.doc.getElementById("timeline-selection").hidden, true, "interrupted drag must hide selection overlay");

    h.doc.getElementById("btn-turns").dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.doc.getElementById("btn-turns").getAttribute("aria-pressed"), "false");
    h.doc.getElementById("btn-next-err").dispatchEvent({ type: "click" });
    await h.settle();
    assert.equal(h.doc.getElementById("btn-turns").getAttribute("aria-pressed"), "true", "jumpError expanding collapsed turn must sync btn-turns");

    const openBtn = h.doc.getElementById("ledger-body").querySelector("[data-open-uri]");
    assert.ok(openBtn, "narrow inline detail file button must render");
    assert.ok(!openBtn.textContent.includes("↗ ↗"), `must not render double arrow: ${openBtn.textContent}`);

    const searchInp = h.doc.getElementById("search-input");
    searchInp.value = "deep";
    searchInp.dispatchEvent({ type: "input" });
    await new Promise((r) => setTimeout(r, 240));
    await h.settle();
    assert.ok(h.api.state.expandedSubagents.has(subL1) && h.api.state.expandedSubagents.has(subL2), "3rd match chain must expand both L1 and L2 completely");

    h.api.state.timelineMode = "realtime";
    h.api.state.timelineZoom = 4;
    h.api.state.timelinePan = 0.2;
    h.api.renderAll();
    const lanes = h.doc.getElementById("timeline-lanes");
    const writesBefore = lanes._innerHTMLWrites;
    track.dispatchEvent({ type: "pointerdown", button: 0, shiftKey: true, pointerId: 2, clientX: 100, clientY: 10 });
    track.dispatchEvent({ type: "pointermove", buttons: 1, shiftKey: true, pointerId: 2, clientX: 140, clientY: 10 });
    assert.equal(h.api.state.panning, true);
    track.dispatchEvent({ type: "pointercancel", pointerId: 2 });
    assert.equal(h.api.state.panning, false);
    assert.ok(lanes._innerHTMLWrites > writesBefore, "cancelling pan with pending RAF must flush final timeline frame");
  } finally {
    h.cleanup();
  }
});

async function main() {
  let passed = 0;
  for (const tCase of TESTS) {
    try {
      await tCase.fn();
      passed += 1;
      console.log(`PASS ${tCase.name}`);
    } catch (err) {
      console.error(`FAIL ${tCase.name}`);
      console.error(err);
      process.exitCode = 1;
    }
  }
  console.log(`\n${passed}/${TESTS.length} frontend DOM interaction tests passed.`);
}

await main();
