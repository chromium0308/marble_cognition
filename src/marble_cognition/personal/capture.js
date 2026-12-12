// Marble Personal capture: reports the owner's own page actions to window.__marble_event.
// Never reports keystrokes; values of secret-looking fields never leave this script.
(() => {
  if (window.__marbleCaptureInstalled) return;
  window.__marbleCaptureInstalled = true;
  if (window !== window.top) return; // top frame only

  const SECRET_WORDS = /pass ?(word|code)|\botp\b|\bcvv\b|\bcvc\b|\bcard\b|\biban\b|\bssn\b|\bpin\b/i;
  const ACTION_ROLES = new Set([
    "button", "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "checkbox", "radio",
    "switch", "option", "combobox",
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
      if (el.isContentEditable) return null; // a rich-text editor: its text is reported when editing ends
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

  // --- rich-text editors (contenteditable, e.g. Linear's ProseMirror title and description) ---------------------
  // Reported once, when editing ends (focus leaves, a click elsewhere, or Cmd/Ctrl+Enter), never per keystroke.
  const editing = new Map(); // editor root -> { text, target, secret, acted }

  function editorRoot(el) {
    if (!el || el.nodeType !== 1 || !el.isContentEditable) return null;
    if (el.tagName.toLowerCase() === "input" || el.tagName.toLowerCase() === "textarea") return null;
    let root = el;
    while (root.parentElement && root.parentElement.isContentEditable) root = root.parentElement;
    return root;
  }

  function placeholderOf(el) {
    for (const a of ["aria-placeholder", "data-placeholder", "placeholder"]) {
      const v = el.getAttribute(a);
      if (v && v.trim()) return clip(v);
    }
    const inner = el.querySelector("[data-placeholder],[aria-placeholder]");
    if (inner) return clip(inner.getAttribute("data-placeholder") || inner.getAttribute("aria-placeholder"));
    return "";
  }

  function editorName(el) {
    const aria = el.getAttribute("aria-label");
    if (aria && aria.trim()) return clip(aria);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const t = by.split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean)
        .map((n) => n.textContent).join(" ");
      if (t.trim()) return clip(t);
    }
    const ph = placeholderOf(el);
    if (ph) return ph;
    const title = el.getAttribute("title");
    return title && title.trim() ? clip(title) : "";
  }

  function editorTarget(el) {
    const name = editorName(el);
    const tag = el.tagName.toLowerCase();
    let selector = "";
    for (const attr of ["data-testid", "data-test-id", "aria-label", "aria-placeholder", "data-placeholder"]) {
      const v = el.getAttribute(attr);
      if (v) {
        const s = `${tag}[${attr}="${q(v)}"]`;
        if (unique(s)) { selector = s; break; }
      }
    }
    if (!selector) selector = stableSelector(el, "textbox", name);
    return { role: "textbox", name, tag, selector, href: "" };
  }

  function editorText(el) { return (el.innerText || "").trim().slice(0, 500); }

  function isSecretEditor(el, name) {
    const hints = [el.getAttribute("aria-label"), el.getAttribute("title"), el.getAttribute("data-placeholder"),
      el.getAttribute("aria-placeholder"), name].map(words).join(" ");
    return SECRET_WORDS.test(hints);
  }

  function flush(root, final) {
    const st = editing.get(root);
    if (!st) return;
    const text = editorText(root);
    // an editor the page removed or hid (a dialog closing after submit) was not edited by the person
    const shown = root.isConnected && root.getClientRects().length > 0;
    if (shown && !st.acted && text !== st.text) {
      send({ kind: "input", target: st.target, value_class: st.secret ? "secret" : valueClass(root, text),
        value: st.secret ? null : text });
    }
    st.text = text;
    if (final) editing.delete(root);
  }

  const flushAll = () => { for (const root of Array.from(editing.keys())) flush(root, false); };

  document.addEventListener("focusin", (e) => {
    const root = editorRoot(realTarget(e));
    if (!root || editing.has(root)) return;
    const target = editorTarget(root);
    editing.set(root, { text: editorText(root), target, secret: isSecretEditor(root, target.name), acted: false });
  }, true);

  document.addEventListener("input", (e) => {
    const root = editorRoot(realTarget(e));
    const st = root && editing.get(root);
    if (st) st.acted = !!root.closest("[data-marble-acting]"); // Marble's own fill is not the person's
  }, true);

  document.addEventListener("focusout", (e) => {
    const root = editorRoot(realTarget(e));
    if (root && editing.has(root)) flush(root, true);
  }, true);

  document.addEventListener("mousedown", flushAll, true); // before a click on another element is reported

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
    flushAll(); // text typed in a rich-text editor goes before the Cmd/Ctrl+Enter that submits it
    const el = realTarget(e);
    const target = el && el.nodeType === 1 && el !== document.body && el !== document.documentElement
      ? describe(el) : null;
    send({ kind: "key", key, target });
  }, true);

  // --- chat messages that ARRIVE after load (Slack-like DOM: data-qa attributes; several fallbacks) -----------------
  // Only messages added after this script started count; history already on the page is marked seen and never sent.
  (() => {
    const MSG_SEL = '[data-qa="message_container"], [data-qa="virtual-list-item"] [data-qa="message_content"], ' +
                    '.c-message_kit__message, [data-marble-message]';
    const SENDER_SEL = '[data-qa="message_sender_name"], [data-qa="message_sender"], .c-message__sender_button, ' +
                       '[data-marble-sender]';
    const TEXT_SEL = '[data-qa="message-text"], .p-rich_text_section, .c-message_kit__blocks, [data-marble-text]';
    const seen = new WeakSet();
    const seenText = new Set();  // a virtual list re-renders old messages on scroll: same sender + text = not new
    let lastSender = "";
    const markAll = (root) => {
      for (const el of root.querySelectorAll ? root.querySelectorAll(MSG_SEL) : []) {
        seen.add(el);
        setTimeout(() => seenText.add(textOf(el)), 0);
      }
    };
    const textOf = (el) => {
      const parts = [...el.querySelectorAll(TEXT_SEL)].filter((t) => !t.parentElement.closest(TEXT_SEL));
      const t = parts.length ? parts.map((p) => p.innerText).join("\n") : "";
      return (t || "").replace(/ /g, " ").trim().slice(0, 2000);
    };
    const senderOf = (el) => {
      const s = el.querySelector(SENDER_SEL);
      if (s && s.innerText.trim()) return s.innerText.trim().slice(0, 80);
      // Slack groups consecutive messages: later ones carry no sender. Walk back to the last named one.
      let prev = el.closest('[data-qa="virtual-list-item"], [role="listitem"]') || el;
      for (let i = 0; i < 30 && prev; i++) {
        prev = prev.previousElementSibling;
        const n = prev && prev.querySelector && prev.querySelector(SENDER_SEL);
        if (n && n.innerText.trim()) return n.innerText.trim().slice(0, 80);
      }
      return lastSender;
    };
    const report = (el) => {
      if (seen.has(el)) return;
      seen.add(el);
      setTimeout(() => {  // let the message render its text
        const text = textOf(el);
        const sender = senderOf(el);
        if (!text || !sender || seenText.has(text)) return;
        seenText.add(text);
        lastSender = sender;
        send({ kind: "message", ts: Date.now() / 1000, title: document.title,
               target: { role: "message", name: sender, tag: el.tagName.toLowerCase(), selector: "", href: "" },
               value: text });
      }, 300);
    };
    const start = () => {
      if (!document.body) return setTimeout(start, 200);
      markAll(document);
      // Slack renders history lazily for a few seconds after load: anything in that window is history too.
      const settledAt = Date.now() + 3000;
      new MutationObserver((muts) => {
        for (const m of muts) for (const n of m.addedNodes) {
          if (n.nodeType !== 1) continue;
          const found = n.matches(MSG_SEL) ? [n] : [...n.querySelectorAll(MSG_SEL)];
          for (const el of found) {
            if (Date.now() < settledAt || el.closest('[aria-busy="true"]')) {
              seen.add(el);
              setTimeout(() => seenText.add(textOf(el)), 300);
              continue;
            }
            report(el);
          }
        }
      }).observe(document.body, { childList: true, subtree: true });
    };
    start();
  })();
})();
