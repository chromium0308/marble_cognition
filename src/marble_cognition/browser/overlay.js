// Marble overlay: a calm shadow-DOM card plus capture-phase event listeners.
// Talks to Python through one binding, window.marbleBridge(payload). Python talks back with window.__marble.render(view).
(() => {
  if (window.__marble) return;

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const send = (p) => {
    try {
      if (typeof window.marbleBridge === "function") window.marbleBridge(p);
    } catch (_) {}
  };
  const NON_TEXT = new Set(["button", "submit", "reset", "checkbox", "radio", "file", "range", "color", "image", "hidden"]);
  const isField = (el) => !!el && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
  const isEditable = (el) =>
    !!el && el.nodeType === 1 &&
    (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT" ||
      (el.tagName === "INPUT" && !NON_TEXT.has(el.type)));
  const isChoice = (el) => el.tagName === "SELECT" || ["date", "checkbox", "radio", "file", "time", "month", "week"].includes(el.type);

  // Accessible name, as a person would read it: button/summary text, or the label text of a field.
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
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const t = clean(by.split(/\s+/).map((id) => (document.getElementById(id) || {}).textContent || "").join(" "));
      if (t) return t;
    }
    if (isField(el)) return labelText(el) || clean(el.placeholder) || el.title || el.name || el.id || "";
    return clean(el.textContent) || el.title || "";
  }
  const INTERACTIVE = "button,summary,a[href],input,textarea,select,label,[role=button],[role=link],[role=tab],[role=option]";

  // --- state -------------------------------------------------------------------------------------------------------
  let exec = 0; // > 0 while the executor acts: its clicks are not the person's
  let host = null, root = null;
  const ui = {};
  let view = { mode: "silent", label: "", verb: "accept", question: "", reason: "", status: "", ok: true, undo: false, card: null,
    profiles: [], user: "", know: [], trust: [] };
  let why = false, pending = null, panel = false;
  const act = { last_key_ms: null, last_pointer_ms: null, editable: false };

  // Events from any Marble element (this card, the teach panel) are ours, not the person's.
  const inOverlay = (e) => e.composedPath().some((n) => n && n.localName && n.localName.startsWith("marble-"));
  const visible = () => !!ui.card && !ui.card.hidden;
  const pushAct = () => {
    act.editable = isEditable(document.activeElement);
    send({ kind: "activity", ...act });
  };
  function emit(type, el, value) {
    if (exec > 0) return;
    const target = accName(el);
    if (target) send({ kind: "event", event: { t_ms: Date.now(), type, target, value: value == null ? null : String(value) } });
  }

  // Tab hidden / shown: the runtime uses it to notice that the person walked off mid-case (fill in the gaps).
  document.addEventListener("visibilitychange", () => send({ kind: "visibility", hidden: document.hidden }));
  // The window lost / regained focus (another window or app in front, which does not always hide the tab).
  window.addEventListener("blur", (e) => { if (e.target === window) send({ kind: "focus", focused: false }); });
  window.addEventListener("focus", (e) => { if (e.target === window) send({ kind: "focus", focused: true }); });

  // --- capture the person's actions ---------------------------------------------------------------------------------
  const on = (type, fn) => document.addEventListener(type, (e) => { if (!exec && !inOverlay(e)) fn(e); }, true);
  on("click", (e) => {
    act.last_pointer_ms = Date.now();
    const el = e.target.closest && e.target.closest(INTERACTIVE);
    // A click on a label is re-dispatched to its control; report that one only.
    if (el && !(el.tagName === "LABEL" && el.control)) emit("click", el);
    pushAct();
  });
  on("input", (e) => {
    const el = e.target;
    if (!isEditable(el) || isChoice(el)) return;
    act.last_key_ms = Date.now();
    emit("type", el, el.value);
    pushAct();
  });
  on("change", (e) => {
    const el = e.target;
    if (isField(el) && isChoice(el)) emit("select", el, el.type === "file" ? null : el.value);
  });
  on("focusin", (e) => { if (isEditable(e.target)) emit("focus", e.target); pushAct(); });
  on("focusout", (e) => { if (isEditable(e.target)) emit("blur", e.target); setTimeout(pushAct, 0); });
  on("keydown", (e) => {
    const plain = !e.altKey && !e.ctrlKey && !e.metaKey;
    const editable = isEditable(document.activeElement);
    // Ctrl/Cmd+Z right after the agent acted: undo that action. In a text field it stays the field's own undo.
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === "z" || e.key === "Z") && !editable && view.undo) {
      e.preventDefault(); e.stopImmediatePropagation();
      send({ kind: "undo" });
      return;
    }
    if (e.key === "Tab" && plain && !e.shiftKey && !editable && view.mode === "offer" && visible()) {
      e.preventDefault(); e.stopImmediatePropagation();
      send({ kind: "accept" });
      return;
    }
    if (e.key === "Escape" && view.mode !== "silent" && visible()) {
      e.preventDefault(); e.stopImmediatePropagation();
      send({ kind: "dismiss" });
      return;
    }
    if ((e.key === "t" || e.key === "T") && plain && !editable) {
      e.preventDefault();
      panel = !panel;
      paint();
      return;
    }
    if (e.key === "?" && plain && !editable) {
      e.preventDefault();
      toggleWhy();
      return;
    }
    act.last_key_ms = Date.now();
    pushAct();
  });

  // --- the card ------------------------------------------------------------------------------------------------------
  const CSS = `
    :host{all:initial}
    [hidden]{display:none!important}
    .card{font:15px/1.4 system-ui,sans-serif;color:#192f31;background:#f5f4ed;border:1px solid #adbcb0;
      border-left:4px solid #bfd383;border-radius:10px;padding:10px 14px;max-width:390px;
      box-shadow:0 4px 18px rgba(25,47,49,.12)}
    .card[data-mode=offer],.card[data-mode=ask]{border-left-color:#486057}
    .card[data-mode=hint] .text{opacity:.6}
    .brand{font-size:11px;font-weight:700;letter-spacing:.1em;color:#486057;margin-right:8px}
    .ask{margin-top:8px;display:flex;gap:6px}
    input{flex:1;min-width:0;font:inherit;font-size:14px;border:1px solid #799084;border-radius:4px;padding:4px 6px;background:#fff;color:#192f31}
    button{font:inherit;font-size:13px;border:1px solid #486057;border-radius:6px;padding:4px 10px;background:#eef5e5;color:#14251e;cursor:pointer}
    button:hover{background:#233e34;color:#fff}
    .why{margin-top:6px;font-size:13px;color:#486057;font-style:italic}
    .card[data-mode=review]{max-width:460px;border-left-color:#486057}
    .review{margin-top:6px;font-size:13px}
    .review h4{margin:0 0 4px;font-size:14px}
    .review ol,.review ul{margin:2px 0 6px;padding-left:18px}
    .review .meta{color:#486057}.review .del{background:#f6dcd3;text-decoration:line-through}.review .add{background:#dcebc8}
    .review .bad{color:#a3361b;font-weight:650}
    .review .buttons{display:flex;gap:6px;margin-top:8px}
    .status{margin-top:6px;font-size:13px;font-weight:650}
    .status.ok{color:#3b5f3b}.status.err{color:#a3361b}
    .who{margin-top:6px;text-align:right;font:13px/1.4 system-ui,sans-serif;color:#192f31}
    .who select{font:inherit;font-size:13px;border:1px solid #799084;border-radius:6px;padding:2px 4px;background:#f5f4ed;color:#192f31}
    .know{margin-top:6px;text-align:left;background:#f5f4ed;border:1px solid #adbcb0;border-radius:10px;padding:8px 12px;max-width:390px;
      box-shadow:0 4px 18px rgba(25,47,49,.12)}
    .know h4{margin:0 0 6px;font-size:13px}
    .know .row{display:flex;gap:8px;align-items:flex-start;margin:4px 0;font-size:13px}
    .know .row span{flex:1}
    .know .none{font-style:italic;color:#486057}
    .card[data-mode=act]{border-left-color:#3b5f3b}
    .trust{margin-top:8px;font-size:13px;border-top:1px solid #adbcb0;padding-top:6px}
    .trust .row{display:flex;gap:6px;align-items:baseline;margin:2px 0}
    .trust .badge{font-weight:700;min-width:48px}.trust .meta{color:#486057}
    .trust .reset{margin-top:4px;font-size:12px;padding:2px 8px}`;

  function mount() {
    if (host || !document.documentElement) return;
    host = document.createElement("marble-overlay");
    host.setAttribute("style", "all:initial;position:fixed;right:20px;bottom:20px;z-index:2147483647");
    root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${CSS}</style>
      <div class="card" aria-live="polite" hidden>
        <div class="main"><span class="brand">MARBLE</span><span class="text"></span></div>
        <div class="ask" hidden><input type="text" aria-label="Your answer" placeholder="Your answer (this case only)">
          <button class="answer" type="button">Answer</button><button class="skip" type="button">Not now</button></div>
        <div class="review" hidden></div>
        <div class="why" hidden></div>
        <div class="status" role="status" hidden></div>
        <div class="trust" hidden><div class="trows"></div><button class="reset" type="button">Reset trust</button></div>
      </div>
      <div class="who" hidden>
        <select aria-label="Profile"></select>
        <button class="aboutbtn" type="button">What you know about me</button>
        <div class="know" hidden><h4>What I know about <span class="whoname"></span></h4><div class="rows"></div>
          <button class="forgetme" type="button">Forget me</button></div>
      </div>`;
    for (const k of ["card", "main", "text", "ask", "review", "why", "status", "trust", "trows", "who", "know", "rows", "whoname"]) ui[k] = root.querySelector("." + k);
    ui.select = root.querySelector("select");
    ui.who.addEventListener("mousedown", (e) => { if (e.target !== ui.select) e.preventDefault(); });
    ui.select.addEventListener("change", () => { const v = ui.select.value; ui.select.blur(); send({ kind: "profile", user_id: v }); });
    root.querySelector(".aboutbtn").addEventListener("click", () => { ui.know.hidden = !ui.know.hidden; });
    root.querySelector(".forgetme").addEventListener("click", () => { ui.know.hidden = true; send({ kind: "forget", what: "me" }); });
    ui.rows.addEventListener("click", (e) => {
      const b = e.target.closest && e.target.closest("button[data-what]");
      if (b) send({ kind: "forget", what: b.dataset.what, key: b.dataset.key || "" });
    });
    ui.input = root.querySelector("input");
    // Never steal focus: clicks on the card's buttons leave focus where it was.
    ui.card.addEventListener("mousedown", (e) => { if (e.target !== ui.input) e.preventDefault(); });
    const submit = () => {
      const text = clean(ui.input.value);
      if (!text) return;
      ui.input.value = "";
      ui.input.blur();
      send({ kind: "answer", text });
    };
    root.querySelector(".reset").addEventListener("click", () => send({ kind: "reset_trust" }));
    root.querySelector(".answer").addEventListener("click", submit);
    root.querySelector(".skip").addEventListener("click", () => { ui.input.value = ""; send({ kind: "dismiss" }); });
    ui.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); submit(); }
      else if (e.key === "Escape") { e.preventDefault(); ui.input.value = ""; ui.input.blur(); send({ kind: "dismiss" }); }
    });
    ui.input.addEventListener("blur", () => { if (pending) { view = pending; pending = null; paint(); } });
    document.documentElement.appendChild(host);
    paint();
    send({ kind: "hello" });
  }

  // The "while you were away" review card: plan, field diff, checks, and Merge / Check out / Close.
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  function paintReview(c) {
    const box = ui.review;
    box.textContent = "";
    if (!c) return;
    box.append(el("h4", "", c.title));
    if (c.steps.length) {
      const ol = el("ol");
      for (const s of c.steps) {
        const li = el("li", "", s.label);
        if (s.meta) li.append(el("span", "meta", " · " + s.meta));
        ol.append(li);
      }
      box.append(ol);
    }
    for (const d of c.diff) {
      const p = el("div", "", d.field + ": ");
      p.append(el("span", "del", d.before), document.createTextNode(" → "), el("span", "add", d.after));
      box.append(p);
    }
    const ul = el("ul");
    for (const k of c.checks) ul.append(el("li", k.ok ? "" : "bad", `${k.ok ? "✓" : "✗"} ${k.name}: ${k.detail}`));
    box.append(ul);
    if (c.question) box.append(el("div", "", "Open question: " + c.question));
    const row = el("div", "buttons");
    const names = { merge: "Merge", checkout: "Check out", close: "Close" };
    for (const b of c.buttons) {
      const btn = el("button", "", names[b] || b);
      btn.type = "button";
      btn.dataset.choice = b;
      btn.addEventListener("click", () => send({ kind: "review", choice: b }));
      row.append(btn);
    }
    box.append(row);
  }

  function paint() {
    if (!ui.card) return;
    const m = view.mode;
    ui.card.dataset.mode = m;
    ui.text.textContent =
      m === "offer" ? `${view.label} · Tab to ${view.verb || "accept"} · Esc to dismiss · ? why` :
      m === "hint" ? view.label || view.reason :
      m === "act" ? `Doing: ${view.label} · Ctrl+Z to undo` :
      m === "ask" ? view.question : "";
    ui.main.hidden = m === "silent" || m === "review";
    ui.review.hidden = m !== "review" || !view.card;
    if (m === "review") paintReview(view.card);
    ui.ask.hidden = m !== "ask";
    // The policy's reasons start with their own tag ("Quiet:", "Waiting:", ...); the card adds one, so drop theirs.
    const reason = clean(view.reason).replace(/^(?:quiet|waiting|asking|offering|hint|staying quiet|why):\s*/i, "");
    ui.why.textContent = (m === "silent" ? "Staying quiet: " : "Why: ") + (reason || "nothing to say yet");
    ui.why.hidden = !why;
    ui.status.textContent = view.status || "";
    ui.status.className = "status " + (view.ok ? "ok" : "err");
    ui.status.hidden = !view.status;
    ui.trust.hidden = !panel;
    ui.trows.textContent = "";
    for (const r of panel ? view.trust || [] : []) {
      const row = document.createElement("div");
      row.className = "row";
      for (const [cls, txt] of [["badge", r.badge], ["say", r.say], ["meta", `${r.progress}${r.recent ? " · " + r.recent : ""}`]]) {
        const el = document.createElement("span");
        el.className = cls;
        el.textContent = txt || "";
        row.appendChild(el);
      }
      ui.trows.appendChild(row);
    }
    if (panel && !(view.trust || []).length) ui.trows.textContent = "No rules have earned or lost trust yet.";
    ui.card.hidden = m === "silent" && !why && !view.status && !panel;
    paintWho();
  }

  let whoKey = "";
  function paintWho() {
    const people = view.profiles || [];
    ui.who.hidden = people.length === 0;
    if (!people.length) return;
    const key = JSON.stringify([people, view.user, view.know]);
    if (key === whoKey) return;
    whoKey = key;
    ui.select.textContent = "";
    for (const p of people) {
      const o = document.createElement("option");
      o.value = p.id; o.textContent = p.name; o.selected = p.id === view.user;
      ui.select.appendChild(o);
    }
    const n = document.createElement("option");
    n.value = "new"; n.textContent = "New person";
    ui.select.appendChild(n);
    ui.whoname.textContent = (people.find((p) => p.id === view.user) || {}).name || view.user;
    ui.rows.textContent = "";
    for (const k of view.know || []) {
      const row = document.createElement("div");
      row.className = "row";
      const t = document.createElement("span");
      t.textContent = k.text;
      const b = document.createElement("button");
      b.type = "button"; b.textContent = "Forget"; b.dataset.what = k.kind; b.dataset.key = k.key;
      row.append(t, b);
      ui.rows.appendChild(row);
    }
    if (!(view.know || []).length) {
      const none = document.createElement("div");
      none.className = "none";
      none.textContent = "Nothing yet. I use the team defaults and the standard timing.";
      ui.rows.appendChild(none);
    }
  }

  function toggleWhy() {
    why = !why;
    paint();
    send({ kind: "why", open: why });
  }

  window.__marble = {
    render(v) {
      const next = { ...view, ...v };
      // Don't yank a question away while the person is answering it.
      if (view.mode === "ask" && next.mode !== "ask" && ui.input && (root.activeElement === ui.input || ui.input.value)) {
        pending = next;
        return;
      }
      view = next;
      paint();
    },
    execBegin() { exec += 1; },
    execEnd() { exec = Math.max(0, exec - 1); },
    toggleWhy,
    state() {
      return {
        mode: view.mode, visible: visible(), review: ui.review && !ui.review.hidden ? ui.review.textContent : "", text: ui.text ? ui.text.textContent : "",
        user: view.user, profiles: (view.profiles || []).map((p) => p.id),
        trust: ui.trust && !ui.trust.hidden ? ui.trows.textContent : "",
        why: ui.why && !ui.why.hidden ? ui.why.textContent : "", status: ui.status && !ui.status.hidden ? ui.status.textContent : "",
      };
    },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
