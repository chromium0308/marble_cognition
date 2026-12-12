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
  let view = { mode: "silent", label: "", verb: "accept", question: "", reason: "", status: "", ok: true, undo: false };
  let why = false, pending = null;
  const act = { last_key_ms: null, last_pointer_ms: null, editable: false };

  const inOverlay = (e) => !!host && e.composedPath().includes(host);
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
    .card{
      --panel:#090e18;--field:#101a2d;--text:#eef5ff;--muted:#a6bbdc;
      --blue:#79afff;--outline:#6e9ff5;--focus:#b8d7ff;
      color-scheme:dark;font:15px/1.4 system-ui,sans-serif;color:var(--text);background:var(--panel);
      border:1px solid #354c72;border-left:4px solid #476aa1;border-radius:10px;padding:10px 14px;
      max-width:390px;box-shadow:0 4px 18px rgba(0,0,0,.4)}
    .card[data-mode=offer],.card[data-mode=ask]{border-left-color:var(--blue)}
    .card[data-mode=hint] .text{color:var(--muted)}
    .brand{font-size:11px;font-weight:700;letter-spacing:.1em;color:var(--blue);margin-right:8px}
    .ask{margin-top:8px;display:flex;gap:6px}
    input{flex:1;min-width:0;font:inherit;font-size:14px;border:1px solid var(--outline);border-radius:4px;
      padding:4px 6px;background:var(--field);color:var(--text)}
    input::placeholder{color:var(--muted);opacity:1}
    button{font:inherit;font-size:13px;border:1px solid var(--outline);border-radius:6px;
      padding:4px 10px;background:#15243d;color:var(--text);cursor:pointer}
    button.answer{background:#194aa4}
    button:hover{background:#285ec2}
    input:focus-visible,button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
    .why{margin-top:6px;font-size:13px;color:var(--muted);font-style:italic}
    .status{margin-top:6px;font-size:13px;font-weight:650}
    .status.ok{color:#a4c8ff}.status.err{color:#ffb3bb}`;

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
        <div class="why" hidden></div>
        <div class="status" role="status" hidden></div>
      </div>`;
    for (const k of ["card", "main", "text", "ask", "why", "status"]) ui[k] = root.querySelector("." + k);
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

  function paint() {
    if (!ui.card) return;
    const m = view.mode;
    ui.card.dataset.mode = m;
    ui.text.textContent =
      m === "offer" ? `${view.label} · Tab to ${view.verb || "accept"} · Esc to dismiss · ? why` :
      m === "hint" ? view.label || view.reason :
      m === "ask" ? view.question : "";
    ui.main.hidden = m === "silent";
    ui.ask.hidden = m !== "ask";
    // The policy's reasons start with their own tag ("Quiet:", "Waiting:", ...); the card adds one, so drop theirs.
    const reason = clean(view.reason).replace(/^(?:quiet|waiting|asking|offering|hint|staying quiet|why):\s*/i, "");
    ui.why.textContent = (m === "silent" ? "Staying quiet: " : "Why: ") + (reason || "nothing to say yet");
    ui.why.hidden = !why;
    ui.status.textContent = view.status || "";
    ui.status.className = "status " + (view.ok ? "ok" : "err");
    ui.status.hidden = !view.status;
    ui.card.hidden = m === "silent" && !why && !view.status;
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
        mode: view.mode, visible: visible(), text: ui.text ? ui.text.textContent : "",
        why: ui.why && !ui.why.hidden ? ui.why.textContent : "", status: ui.status && !ui.status.hidden ? ui.status.textContent : "",
      };
    },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
