// Marble Personal capture: reports the owner's own page actions to window.__marble_event.
// Never reports keystrokes; values of secret-looking fields never leave this script.
(() => {
  if (window.__marbleCaptureInstalled) return;
  window.__marbleCaptureInstalled = true;
  if (window !== window.top) return; // top frame only

  const SECRET_WORDS = /pass ?(word|code)|\botp\b|\bcvv\b|\bcvc\b|\bcard\b|\biban\b|\bssn\b|\bpin\b/i;
  const ACTION_ROLES = new Set([
    "button", "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "checkbox", "radio",
    "switch", "option",
  ]);
  const TEXT_TYPES = new Set(["text", "search", "email", "url", "tel", "number", "date", "datetime-local",
    "month", "week", "time", "password", ""]);

  const clip = (s, n = 80) => (s || "").replace(/\s+/g, " ").trim().slice(0, n);
  const words = (s) => (s || "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_\-.\[\]]+/g, " ");

  function send(payload) {
    const fn = window.__marble_event;
    if (typeof fn !== "function") return;
    payload.ts = Date.now() / 1000;
    payload.title = document.title || "";
    try { fn(payload); } catch (_) { /* never break the page */ }
  }

  function implicitRole(el) {
    const explicit = (el.getAttribute("role") || "").trim().split(/\s+/)[0];
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === "a" && el.hasAttribute("href")) return "link";
    if (tag === "button" || tag === "summary") return "button";
    if (tag === "select") return el.multiple ? "listbox" : "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "form") return "form";
    if (tag === "input") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "checkbox") return "checkbox";
      if (t === "radio") return "radio";
      if (["button", "submit", "reset", "image"].includes(t)) return "button";
      if (t === "search") return "searchbox";
      if (t === "number") return "spinbutton";
      return "textbox";
    }
    return "";
  }

  function textOf(el) {
    return clip(el.innerText !== undefined ? el.innerText : el.textContent);
  }

  function labelText(el) {
    const parts = [];
    if (el.labels && el.labels.length) {
      for (const l of el.labels) {
        const clone = l.cloneNode(true);
        clone.querySelectorAll("input,select,textarea").forEach((c) => c.remove());
        parts.push(clone.textContent);
      }
    }
    return clip(parts.join(" "));
  }

  function accessibleName(el) {
    const aria = el.getAttribute("aria-label");
    if (aria && aria.trim()) return clip(aria);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const t = by.split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean)
        .map((n) => n.textContent).join(" ");
      if (t.trim()) return clip(t);
    }
    const lab = labelText(el);
    if (lab) return lab;
    const tag = el.tagName.toLowerCase();
    if (tag === "input") {
      const t = (el.getAttribute("type") || "").toLowerCase();
      if (["button", "submit", "reset"].includes(t) && el.value) return clip(el.value);
    }
    const title = el.getAttribute("title");
    if (title && title.trim()) return clip(title);
    const ph = el.getAttribute("placeholder");
    if (ph && ph.trim()) return clip(ph);
    const alt = el.getAttribute("alt");
    if (alt && alt.trim()) return clip(alt);
    if (["input", "select", "textarea"].includes(tag)) return "";
    return textOf(el);
  }

  const css = (s) => (window.CSS && CSS.escape ? CSS.escape(s) : s.replace(/[^\w-]/g, "\\$&"));
  const q = (s) => s.replace(/\\/g, "\\\\").replace(/"/g, '\\"');

  function autoId(id) {
    return /\d{3,}/.test(id) || /^[:_]|[:]/.test(id) || /^[0-9a-f]{8,}$/i.test(id) || id.length > 40 ||
      /^(ember|react|ext-|yui_|gwt-|mui-|radix-|headlessui-)/i.test(id) || /[0-9a-f]{8}-[0-9a-f]{4}/i.test(id);
  }

  function unique(sel) {
    try { return document.querySelectorAll(sel).length === 1; } catch (_) { return false; }
  }

  function stableSelector(el, role, name) {
    const tag = el.tagName.toLowerCase();
    const id = el.getAttribute("id");
    if (id && !autoId(id) && unique("#" + css(id))) return "#" + css(id);
    for (const attr of ["data-testid", "data-test-id", "data-test", "data-qa", "data-cy"]) {
      const v = el.getAttribute(attr);
      if (v) {
        const s = `[${attr}="${q(v)}"]`;
        if (unique(s)) return s;
      }
    }
    const aria = el.getAttribute("aria-label");
    if (aria) {
      const s = `${tag}[aria-label="${q(aria)}"]`;
      if (unique(s)) return s;
    }
    const nm = el.getAttribute("name");
    if (nm) {
      const s = `${tag}[name="${q(nm)}"]`;
      if (unique(s)) return s;
    }
    if (role && name) return `role=${role}[name="${q(name)}"]`;
    // last resort: a short tag path from the nearest stable ancestor, nth-of-type only where needed
    const path = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && path.length < 5) {
      const ct = cur.tagName.toLowerCase();
      const cid = cur.getAttribute("id");
      if (cur !== el && cid && !autoId(cid)) { path.unshift("#" + css(cid)); break; }
      let part = ct;
      const parent = cur.parentElement;
      if (parent) {
        const sibs = Array.from(parent.children).filter((c) => c.tagName === cur.tagName);
        if (sibs.length > 1) part += `:nth-of-type(${sibs.indexOf(cur) + 1})`;
      }
      path.unshift(part);
      if (ct === "body") break;
      cur = parent;
    }
    return path.join(" > ");
  }

  function stripUrl(u) {
    try { const x = new URL(u, location.href); return x.origin + x.pathname; } catch (_) { return ""; }
  }

  function describe(el) {
    const role = implicitRole(el);
    const name = accessibleName(el);
    const tag = el.tagName.toLowerCase();
    const t = { role, name, tag, selector: stableSelector(el, role, name), href: "" };
    if (tag === "a" && el.getAttribute("href")) t.href = stripUrl(el.href);
    return t;
  }

  function isSecret(el) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "input" && type === "password") return true;
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/(^|\s)cc-|one-time-code|current-password|new-password/.test(ac)) return true;
    const hints = [el.getAttribute("name"), el.getAttribute("id"), el.getAttribute("aria-label"),
      el.getAttribute("placeholder"), el.getAttribute("title"), labelText(el)]
      .map(words).join(" ");
    return SECRET_WORDS.test(hints);
  }

  function valueClass(el, v) {
    if (!v) return "empty";
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (type === "email" || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)) return "email";
    if (type === "url" || /^https?:\/\//i.test(v)) return "url";
    if (["date", "datetime-local", "month", "week"].includes(type) ||
        /^\d{4}-\d{2}-\d{2}/.test(v) || /^\d{1,2}[\/.]\d{1,2}[\/.]\d{2,4}$/.test(v)) return "date";
    if (type === "number" || /^[-+]?[\d,]*\.?\d+$/.test(v.trim())) return "number";
    return "text";
  }

  const CONTAINERS = new Set(["form", "section", "nav", "main", "aside", "header", "footer", "dialog",
    "article", "table", "ul", "ol", "body", "html", "fieldset"]);

  // a labelled element that behaves like a control (focusable or pointer), not a labelled region or form
  function labelledControl(el) {
    if (CONTAINERS.has(el.tagName.toLowerCase())) return false;
    const role = (el.getAttribute("role") || "").trim();
    if (role && !ACTION_ROLES.has(role)) return false;
    if (el.hasAttribute("tabindex") || el.hasAttribute("onclick")) return true;
    try { return getComputedStyle(el).cursor === "pointer"; } catch (_) { return false; }
  }

  function actionable(start) {
    for (let el = start; el && el.nodeType === 1; el = el.parentElement || (el.getRootNode() && el.getRootNode().host)) {
      const tag = el.tagName.toLowerCase();
      const role = (el.getAttribute("role") || "").trim();
      if (tag === "a" && el.hasAttribute("href")) return el;
      if (tag === "button" || tag === "summary") return el;
      if (tag === "input") {
        const t = (el.getAttribute("type") || "text").toLowerCase();
        return ["button", "submit", "reset", "image", "checkbox", "radio"].includes(t) ? el : null;
      }
      if (["select", "textarea", "option"].includes(tag)) return null;
      if (role && ACTION_ROLES.has(role)) return el;
      if (tag === "label") return el.control ? null : el; // the control's own click is reported
      if (el.hasAttribute("aria-label") && labelledControl(el)) return el;
      if (tag === "body" || tag === "html") return null;
    }
    return null;
  }

  const realTarget = (e) => (e.composedPath && e.composedPath()[0]) || e.target;

  document.addEventListener("click", (e) => {
    const el = actionable(realTarget(e));
    if (!el) return;
    send({ kind: "click", target: describe(el) });
  }, true);

  document.addEventListener("change", (e) => {
    const el = realTarget(e);
    if (!el || el.nodeType !== 1) return;
    const tag = el.tagName.toLowerCase();
    if (tag === "select") {
      const secret = isSecret(el);
      const text = Array.from(el.selectedOptions || []).map((o) => clip(o.textContent, 200)).join(", ");
      send({ kind: "select", target: describe(el), value_class: secret ? "secret" : "choice",
        value: secret ? null : text });
      return;
    }
    if (tag === "textarea" || (tag === "input" && TEXT_TYPES.has((el.getAttribute("type") || "").toLowerCase()))) {
      const secret = isSecret(el);
      send({ kind: "input", target: describe(el), value_class: secret ? "secret" : valueClass(el, el.value),
        value: secret ? null : String(el.value).slice(0, 500) });
    }
  }, true);

  document.addEventListener("submit", (e) => {
    const form = realTarget(e);
    if (!form || form.nodeType !== 1) return;
    send({ kind: "submit", target: describe(form) });
  }, true);

  document.addEventListener("keydown", (e) => {
    if (!e.isTrusted) return;
    const mod = e.ctrlKey || e.metaKey;
    let key = null;
    if (e.key === "Enter") key = mod ? (e.metaKey ? "Cmd+Enter" : "Ctrl+Enter") : "Enter";
    else if (e.key === "Escape") key = "Escape";
    else if (mod && !e.altKey && (e.key === "s" || e.key === "S")) key = e.metaKey ? "Cmd+S" : "Ctrl+S";
    if (!key) return;
    const el = realTarget(e);
    const target = el && el.nodeType === 1 && el !== document.body && el !== document.documentElement
      ? describe(el) : null;
    send({ kind: "key", key, target });
  }, true);
})();
