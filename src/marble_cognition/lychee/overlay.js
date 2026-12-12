// Lychee overlay: a small shadow-DOM card plus capture-phase listeners, installed on both desks (Slack and Jira).
// Talks to Python through one binding, window.lycheeBridge(payload). Python talks back with window.__lychee.render(view).
// Ideas copied from marble_cognition/browser/overlay.js (not shared: that file belongs to another lane).
(() => {
  if (window.__lychee) return;

  const APP = (location.pathname.split("/").pop() || "").toLowerCase().startsWith("jira") ? "jira" : "slack";
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const send = (p) => {
    try {
      if (typeof window.lycheeBridge === "function") window.lycheeBridge({ app: APP, ...p });
    } catch (_) {}
  };
  const NON_TEXT = new Set(["button", "submit", "reset", "checkbox", "radio", "file", "range", "color", "image", "hidden"]);
  const isField = (el) => !!el && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
  const isEditable = (el) =>
    !!el && el.nodeType === 1 &&
    (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT" ||
      (el.tagName === "INPUT" && !NON_TEXT.has(el.type)));
  const isChoice = (el) => el.tagName === "SELECT" || ["date", "checkbox", "radio", "file", "time", "month", "week"].includes(el.type);

  // Accessible name as a person reads it: button text, or the label text of a field.
  function labelText(el) {
    const lab = (el.labels && el.labels[0]) || el.closest("label");
    if (!lab) return "";
    const c = lab.cloneNode(true);
    c.querySelectorAll("input,textarea,select,button").forEach((x) => x.remove());
    return clean(c.textContent);
  }
  function accName(el) {
    if (!el || el.nodeType !== 1) return "";
    const aria = el.getAttribute("aria-label");
    if (aria) return clean(aria);
    if (isField(el)) return labelText(el) || clean(el.placeholder) || el.title || el.name || el.id || "";
    return clean(el.textContent) || el.title || "";
  }
  const INTERACTIVE = "button,summary,a[href],input,textarea,select,label,[role=button],[role=link],[role=tab],[role=option]";

  // The message a control belongs to: its article, or the open thread pane.
  function msgIdOf(el) {
    const art = el.closest && el.closest("article.msg");
    if (art && art.dataset.msgId) return art.dataset.msgId;
    if (APP === "slack" && el.closest && el.closest("#thread") && window.__slack && window.__slack.openThreadId) {
      return window.__slack.openThreadId() || null;
    }
    return null;
  }

  // --- state ---------------------------------------------------------------------------------------------------------
  let exec = 0; // > 0 while Lychee's executor acts: its clicks are not the person's demonstration
  let host = null;
  const ui = {};
  let view = { mode: "silent" };
  let why = false;
  let acceptedAt = 0;
  let accepted = ""; // the card (mode|chip|sub) a Tab already accepted; cleared when the card changes
  const act = { last_key_ms: null, last_pointer_ms: null, last_action_ms: null };
  // A caret that the person did not put there (the desk focuses the Reply box when a thread opens) does not count as
  // "typing in a field": it would keep Lychee silent forever. Own it by pointer/Tab/typing, or by having content in it.
  let owned = null, downEl = null, downAt = 0, tabAt = 0;
  const busy = () => {
    const a = document.activeElement;
    if (!isEditable(a) || !document.hasFocus()) return false;
    return owned === a || (a.value !== undefined && a.value !== "");
  };
  // Any focused text control (even one the desk focused by itself) owns the keyboard: Lychee's keys pass through to it.
  const typingHere = () => isEditable(document.activeElement);
  // Lychee never moves or blurs the person's caret. Keys (Tab, digits, u) reach Lychee only when no field is focused;
  // the card says so and offers a button for every step, which works whatever has the keyboard.
  const inOverlay = (e) => !!host && e.composedPath().includes(host);
  let lastPush = 0;
  const pushAct = (force) => {
    const now = Date.now();
    if (!force && now - lastPush < 120) return;
    lastPush = now;
    send({ kind: "activity", ...act, editable: busy() });
  };
  function emit(type, el, value, e) {
    if (exec > 0) return;
    const target = accName(el);
    if (!target) return;
    const ev = { app: APP, t_ms: Date.now(), type, target, value: value == null ? null : String(value), msg_id: msgIdOf(el) };
    if (e && typeof e.clientX === "number") { ev.x = Math.round(e.clientX); ev.y = Math.round(e.clientY); }
    send({ kind: "event", event: ev });
  }

  // --- capture the person's actions ---------------------------------------------------------------------------------
  const on = (type, fn) => document.addEventListener(type, (e) => { if (!exec && !inOverlay(e)) fn(e); }, true);
  on("pointerdown", (e) => { downEl = e.target; downAt = Date.now(); });
  on("mousemove", () => { act.last_pointer_ms = Date.now(); pushAct(false); });
  on("click", (e) => {
    act.last_pointer_ms = act.last_action_ms = Date.now();
    const el = e.target.closest && e.target.closest(INTERACTIVE);
    if (el && !(el.tagName === "LABEL" && el.control)) emit("click", el, null, e);
    pushAct(true);
  });
  on("input", (e) => {
    const el = e.target;
    if (!isEditable(el) || isChoice(el)) return;
    owned = el;
    act.last_key_ms = act.last_action_ms = Date.now();
    emit("type", el, el.value);
    pushAct(true);
  });
  on("change", (e) => {
    const el = e.target;
    if (isField(el) && isChoice(el)) {
      act.last_action_ms = Date.now();
      emit("select", el, el.type === "file" ? null : el.value);
    }
  });
  on("focusin", (e) => {
    const el = e.target;
    if (isEditable(el)) {
      if ((downEl && (el === downEl || el.contains(downEl)) && Date.now() - downAt < 400) || Date.now() - tabAt < 400) owned = el;
      emit("focus", el);
    }
    pushAct(true);
    paint();
  });
  on("focusout", (e) => {
    if (isEditable(e.target)) { if (owned === e.target) owned = null; emit("blur", e.target); }
    setTimeout(() => { pushAct(true); paint(); }, 0);
  });

  document.addEventListener("keydown", (e) => {
    if (exec || inOverlay(e)) return;
    const plain = !e.altKey && !e.ctrlKey && !e.metaKey;
    const editable = typingHere();
    const mode = view.mode, shown = visible();
    const key = e.key;
    if (key === "Tab") tabAt = Date.now();
    if (key === "Tab" && plain && !e.shiftKey && !editable && shown && (mode === "offer" || mode === "preview" || mode === "reply")) {
      e.preventDefault(); e.stopImmediatePropagation();
      // One card, one accept: a held Tab (auto-repeat) or a quick second press on the same card is swallowed here; the
      // runtime also ignores an accept whose stage is not the card it is on.
      const card = mode + "|" + (view.chip || "") + "|" + (view.sub || "");
      if (e.repeat || (card === accepted && Date.now() - acceptedAt < 2000)) return;
      accepted = card; acceptedAt = Date.now();
      send({ kind: "accept", stage: mode, t_ms: Date.now() });
      return;
    }
    if (key === "Escape" && shown && (mode === "offer" || mode === "ask" || mode === "preview" || mode === "reply")) {
      e.preventDefault(); e.stopImmediatePropagation();
      act.last_key_ms = act.last_action_ms = Date.now();
      send({ kind: "dismiss" });
      pushAct(true);
      return;
    }
    if (key === "Escape" && why) { why = false; paint(); return; }
    if (plain && !editable && shown && mode === "ask" && /^[1-9]$/.test(key) && Number(key) <= (view.options || []).length) {
      e.preventDefault(); e.stopImmediatePropagation();
      act.last_key_ms = act.last_action_ms = Date.now();
      send({ kind: "answer", index: Number(key) - 1 });
      pushAct(true);
      return;
    }
    const undoKey = (plain && key.toLowerCase() === "u") || ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && key.toLowerCase() === "z");
    if (undoKey && !editable && shown && view.undo > 0) {
      e.preventDefault(); e.stopImmediatePropagation();
      act.last_key_ms = act.last_action_ms = Date.now();
      send({ kind: "undo" });
      pushAct(true);
      return;
    }
    // "?" works outside text fields; Ctrl+/ works everywhere, including inside a field (it types nothing there).
    const whyKey = (key === "?" && plain && !editable) || (key === "/" && e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey);
    if (whyKey) {
      e.preventDefault();
      why = !why;
      paint();
      send({ kind: "why", open: why });
      return;
    }
    act.last_key_ms = act.last_action_ms = Date.now();
    pushAct(true);
  }, true);

  // The Jira "Created SHOP-n" toast is something the person sees, not something they do: report it as an observation.
  let lastCreated = "";
  function watchToast() {
    const t = document.getElementById("toast");
    if (!t) return;
    const check = () => {
      const m = !t.hidden && /Created\s+([A-Z][A-Z0-9]*-\d+)/.exec(t.textContent || "");
      if (!m || m[1] === lastCreated) return;
      lastCreated = m[1];
      const u = t.querySelector(".url");
      const url = u ? clean(u.textContent) : "https://northwind.jira.test/browse/" + m[1];
      if (exec > 0) return;
      send({ kind: "event", event: { app: APP, t_ms: Date.now(), type: "observe", target: "Created " + m[1], value: url, msg_id: null } });
    };
    new MutationObserver(check).observe(t, { childList: true, subtree: true, attributes: true, characterData: true });
  }

  // --- the card ------------------------------------------------------------------------------------------------------
  const PINK = "#d6336c";
  const NOTE = "Your cursor is in a text box, so keys type there: click outside it, then press the key, or use the buttons.";
  const CSS = `
    :host{all:initial}
    [hidden]{display:none!important}
    .card{font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#2a1d22;background:#fffafb;border:1px solid #ecd3da;
      border-left:4px solid ${PINK};border-radius:12px;padding:10px 14px;width:340px;max-width:calc(100vw - 60px);box-shadow:0 6px 22px rgba(80,20,40,.14)}
    .card[data-mode=preview]{width:430px}
    .head{display:flex;align-items:center;gap:7px;margin-bottom:4px}
    .dot{width:10px;height:10px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#ffd1dc,${PINK})}
    .brand{font-weight:700;font-size:12px;letter-spacing:.06em;color:${PINK}}
    .mode{margin-left:auto;font-size:11px;color:#9a7f88}
    .chip{font-weight:600;font-size:15px}
    .sub{margin-top:2px;color:#5b4650;font-size:13px}
    .opts{margin-top:8px;display:flex;flex-wrap:wrap;gap:6px}
    .opt{font-size:13px;border:1px solid #ecd3da;border-radius:8px;padding:3px 8px;background:#fff}
    kbd{font:600 12px ui-monospace,Menlo,monospace;background:#f6e4ea;border:1px solid #e3bfca;border-radius:4px;padding:0 5px;margin-right:4px}
    dl{margin:8px 0 0;display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-size:12.5px;max-height:calc(100vh - 230px);overflow:auto}
    dt{color:#9a7f88;white-space:nowrap}
    dd{margin:0;word-break:break-word;white-space:pre-wrap}
    .status{margin-top:8px;font-size:13px;color:#2a1d22}
    .status.bad{color:#b42318}
    .undo{margin-top:4px;font-size:13px;font-weight:600;color:${PINK}}
    .why{margin-top:8px;padding-top:6px;border-top:1px dashed #ecd3da;font-size:12px;color:#5b4650}
    .foot{margin-top:8px;font-size:11px;color:#9a7f88}
    .opt{cursor:pointer;pointer-events:auto;color:inherit;font:inherit;font-size:13px}
    .opt:hover,.btn:hover{border-color:${PINK}}
    .btns{margin-top:8px;display:flex;flex-wrap:wrap;gap:6px}
    .btn{pointer-events:auto;cursor:pointer;font:600 13px system-ui,sans-serif;color:#2a1d22;background:#fff;border:1px solid #e3bfca;border-radius:8px;padding:4px 12px}
    .btn.primary{color:#fff;background:${PINK};border-color:${PINK}}
    .note{margin-top:8px;font-size:12px;color:#8a5a00;background:#fff6e0;border-radius:6px;padding:4px 8px}
    .undo button{pointer-events:auto;cursor:pointer;font:600 13px system-ui,sans-serif;color:${PINK};background:#fff;border:1px solid #e3bfca;border-radius:8px;padding:2px 10px}
  `;
  function build() {
    host = document.createElement("lychee-overlay");
    // Bottom-right, but clear of what the desks keep there: Slack's thread pane (360 px) and the Jira toast.
    const right = APP === "jira" ? 20 : 380, bottom = APP === "jira" ? 96 : 20;
    host.style.cssText = `position:fixed;right:${right}px;bottom:${bottom}px;z-index:2147483647;pointer-events:none`;
    const root = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CSS;
    root.append(style);
    const card = document.createElement("div");
    card.className = "card";
    card.hidden = true;
    card.innerHTML =
      '<div class="head"><span class="dot"></span><span class="brand">Lychee</span><span class="mode"></span></div>' +
      '<div class="chip"></div><div class="sub"></div><div class="opts"></div><dl></dl>' +
      '<div class="btns"></div><div class="status"></div><div class="undo"><button type="button"></button></div>' +
      '<div class="note"></div><div class="why"></div><div class="foot"></div>';
    root.append(card);
    ui.card = card;
    for (const k of ["mode", "chip", "sub", "opts", "dl", "btns", "status", "undo", "note", "why", "foot"]) ui[k] = card.querySelector("." + k) || card.querySelector(k);
    ui.undoBtn = ui.undo.querySelector("button");
    // Clickable Undo: works while a field has the keyboard (u / Ctrl+Z then belong to the field).
    ui.undoBtn.addEventListener("click", (e) => { e.stopPropagation(); if (view.undo > 0) send({ kind: "undo" }); });
    // A click on the card must not take the caret out of the person's text box.
    card.addEventListener("mousedown", (e) => e.preventDefault());
    (document.documentElement || document).append(host);
  }
  const visible = () => !!ui.card && !ui.card.hidden;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

  // Slack: put the card where it does not cover the message being filed (nor the Reply box). Candidates are tried in order;
  // the one that overlaps the message's text lines and the composer least wins. Jira keeps its fixed corner.
  function textRects(root) {
    const out = [];
    if (!root) return out;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.textContent.trim()) continue;
      const r = document.createRange();
      r.selectNodeContents(n);
      for (const q of r.getClientRects()) if (q.width > 0 && q.height > 0) out.push(q);
    }
    return out;
  }
  const overlap = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  const pin = (c) => `position:fixed;z-index:2147483647;pointer-events:none;right:${c.right}px;` + (c.top != null ? `top:${c.top}px` : `bottom:${c.bottom}px`);
  function place() {
    if (!host || APP !== "slack") return;
    const pane = document.getElementById("thread");
    const paneW = pane && !pane.hidden ? pane.getBoundingClientRect().width : 0;
    const id = view.msg_id;
    const art = id && document.querySelector(`article.msg[data-msg-id="${id}"]`);
    const avoid = [...textRects(art)];
    if (paneW) {
      avoid.push(...textRects(document.getElementById("thread-root")));
      for (const sel of ["#reply-text", "#send-reply"]) { const e = document.querySelector(sel); if (e) avoid.push(e.getBoundingClientRect()); }
    }
    const cands = [{ right: paneW + 20, bottom: 20 }, { right: paneW + 20, top: 64 }, { right: 8, top: 250 }, { right: 20, bottom: 20 }, { right: 20, top: 64 }];
    if (art) {  // no thread pane to hide behind: sit just below the message, or just above it
      const a = art.getBoundingClientRect(), h = host.getBoundingClientRect().height;
      cands.push({ right: 20, top: a.bottom + 12 }, { right: 20, top: a.top - h - 12 });
    }
    let best = null;
    for (const c of cands) {
      host.style.cssText = pin(c);
      const r = host.getBoundingClientRect();
      const cost = avoid.reduce((t, q) => t + overlap(r, q), 0) + (r.top < 0 || r.bottom > innerHeight ? 1e9 : 0);
      if (!best || cost < best.cost) best = { c, cost };
      if (cost === 0) break;
    }
    host.style.cssText = pin(best.c);
  }

  function paint() {
    if (!ui.card) return;
    const v = view, m = v.mode || "silent";
    const hasStatus = !!v.status, hasUndo = v.undo > 0;
    ui.card.dataset.mode = m;
    ui.card.hidden = !(m !== "silent" || hasStatus || why);
    ui.mode.textContent = { offer: "offer", ask: "question", preview: "preview", reply: "reply", working: "working", done: "done", silent: "quiet" }[m] || m;
    ui.chip.textContent = v.chip || "";
    ui.chip.hidden = !v.chip;
    ui.sub.textContent = v.sub || "";
    ui.sub.hidden = !v.sub;
    ui.opts.replaceChildren();
    for (const [i, o] of (v.options || []).entries()) {
      const s = el("button", "opt");
      s.type = "button";
      s.setAttribute("aria-label", o);
      s.append(el("kbd", "", String(i + 1)), document.createTextNode(o));
      s.addEventListener("click", (e) => { e.stopPropagation(); act.last_action_ms = Date.now(); send({ kind: "answer", index: i }); pushAct(true); });
      ui.opts.append(s);
    }
    ui.opts.hidden = !(v.options || []).length;
    ui.dl.replaceChildren();
    for (const [k, val] of v.fields || []) ui.dl.append(el("dt", "", k), el("dd", "", val));
    ui.dl.hidden = !(v.fields || []).length;
    ui.btns.replaceChildren();
    for (const b of v.buttons || []) {
      const n = el("button", "btn" + (b.primary ? " primary" : ""), b.label);
      n.type = "button";
      n.addEventListener("click", (e) => { e.stopPropagation(); act.last_action_ms = Date.now(); send(b.stage ? { kind: b.kind, stage: b.stage } : { kind: b.kind }); pushAct(true); });
      ui.btns.append(n);
    }
    ui.btns.hidden = !(v.buttons || []).length;
    // The keys below only work when no text box has the keyboard; say so instead of moving the person's caret.
    const keyMode = m === "offer" || m === "ask" || m === "preview" || m === "reply";
    ui.note.textContent = keyMode && typingHere() ? NOTE : "";
    ui.note.hidden = !ui.note.textContent;
    ui.status.textContent = v.status || "";
    ui.status.className = "status" + (v.ok === false ? " bad" : "");
    ui.status.hidden = !hasStatus;
    ui.undoBtn.textContent = hasUndo ? `Undo (${v.undo} s)` : "";
    ui.undo.hidden = !hasUndo;
    ui.why.textContent = why ? "Why: " + (v.reason || "no reason yet") : "";
    ui.why.hidden = !why;
    ui.foot.textContent = v.hint || "";
    ui.foot.hidden = !v.hint;
    if (!ui.card.hidden) place();
  }

  window.__lychee = {
    app: APP,
    render(v) { view = v || { mode: "silent" }; if (accepted && accepted !== (view.mode + "|" + (view.chip || "") + "|" + (view.sub || ""))) accepted = ""; paint(); },
    exec(on) { exec = Math.max(0, exec + (on ? 1 : -1)); },
    state() {
      return {
        app: APP, visible: visible(), mode: view.mode, chip: ui.chip ? ui.chip.textContent : "", sub: ui.sub ? ui.sub.textContent : "",
        options: (view.options || []).slice(), buttons: (view.buttons || []).map((b) => b.label), note: ui.note && !ui.note.hidden ? ui.note.textContent : "", fields: (view.fields || []).slice(), status: view.status || "", undo: view.undo || 0,
        why: why, clipped: !!ui.dl && !ui.dl.hidden && ui.dl.scrollHeight > ui.dl.clientHeight + 1, whyText: ui.why ? ui.why.textContent : "", hint: view.hint || "", reason: view.reason || "",
      };
    },
  };

  const boot = () => {
    if (!host) build();
    watchToast();
    send({ kind: "hello" });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot, { once: true });
  else boot();
})();
