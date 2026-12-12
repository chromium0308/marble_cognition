// Marble teach panel: the "why?" field, the Learned card (Keep / Edit / Discard) and the rule list.
// A second shadow-DOM host (<marble-teach>, bottom-left) so it never touches the overlay card. Python drives it with
// window.__teach.render(view); it answers through the overlay's binding with messages whose kind starts "teach_".
(() => {
  if (window.__teach) return;
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const send = (p) => {
    try {
      if (typeof window.marbleBridge === "function") window.marbleBridge(p);
    } catch (_) {}
  };

  let host = null, root = null, open = false, editing = false;
  const ui = {};
  let view = { stage: "idle", case: "", cases: [], lines: [], rules: [], pinned: [], notice: "", ok: true,
               why_default: "", question: "" };

  const CSS = `
    :host{all:initial}
    [hidden]{display:none!important}
    .panel{font:14px/1.4 system-ui,sans-serif;color:#192f31;width:360px}
    .card,.rules,.bar{background:#f5f4ed;border:1px solid #adbcb0;border-radius:10px;box-shadow:0 4px 18px rgba(25,47,49,.12)}
    .card{border-left:4px solid #bfd383;padding:10px 12px;margin-bottom:8px}
    .card[data-stage=problem]{border-left-color:#a3361b}
    .card[data-stage=learned]{border-left-color:#486057}
    .brand{font-size:11px;font-weight:700;letter-spacing:.1em;color:#486057;margin-right:8px}
    .line{margin:2px 0}
    .row{margin-top:8px;display:flex;gap:6px}
    input,select{flex:1;min-width:0;font:inherit;font-size:14px;border:1px solid #799084;border-radius:4px;padding:4px 6px;background:#fff;color:#192f31}
    select{flex:0 1 auto}
    button{font:inherit;font-size:13px;border:1px solid #486057;border-radius:6px;padding:4px 10px;background:#eef5e5;color:#14251e;cursor:pointer}
    button:hover{background:#233e34;color:#fff}
    .bar{padding:6px 10px;display:flex;gap:8px;align-items:center}
    .bar .grow{flex:1}
    .rules{margin-top:8px;padding:8px 12px;max-height:230px;overflow:auto}
    .rules ul{margin:0;padding:0;list-style:none}
    .rules li{padding:4px 0;border-bottom:1px solid #dde3d4;display:flex;gap:8px;align-items:baseline}
    .rules li:last-child{border-bottom:0}
    .rules .t{flex:1}.rules small{color:#486057;display:block}
    .tag{font-size:11px;font-weight:700;color:#a3361b;margin-right:6px}
    .notice{margin-top:8px;font-size:13px;font-weight:650;padding:0 4px}
    .notice.ok{color:#3b5f3b}.notice.err{color:#a3361b}`;

  function mount() {
    if (host || !document.documentElement) return;
    host = document.createElement("marble-teach");
    host.setAttribute("style", "all:initial;position:fixed;left:20px;bottom:20px;z-index:2147483646");
    root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${CSS}</style>
      <div class="panel">
        <div class="card" hidden>
          <div class="lines"></div>
          <div class="row whyrow" hidden><input class="why" type="text" aria-label="Why? (optional)" placeholder="Why this one? (optional, one line)">
            <button class="learn" type="button">Learn</button><button class="skip" type="button">Skip</button></div>
          <div class="row decide" hidden><button class="keep" type="button">Keep</button><button class="edit" type="button">Edit</button><button class="discard" type="button">Discard</button></div>
          <div class="row editrow" hidden><input class="edit-in" type="text" aria-label="Edit the sentence" placeholder="Say it again in one sentence">
            <button class="relearn" type="button">Relearn</button><button class="cancel" type="button">Cancel</button></div>
          <div class="row problem" hidden><button class="ok" type="button">OK</button></div>
        </div>
        <div class="bar"><span class="brand">TEACH</span>
          <select class="cases" aria-label="Case"></select><span class="grow"></span>
          <button class="toggle" type="button" aria-expanded="false">Rules (0)</button></div>
        <div class="rules" hidden><ul></ul></div>
        <div class="notice" role="status" hidden></div>
      </div>`;
    for (const k of ["card", "lines", "whyrow", "why", "decide", "editrow", "edit-in", "problem", "cases", "toggle", "rules", "notice"])
      ui[k] = root.querySelector("." + k);
    ui.list = root.querySelector(".rules ul");
    // Never steal focus: clicks on buttons leave focus where it was; inputs and the select take it normally.
    root.querySelector(".panel").addEventListener("mousedown", (e) => {
      if (!["INPUT", "SELECT", "OPTION"].includes(e.target.tagName)) e.preventDefault();
    });
    for (const input of [ui.why, ui["edit-in"]]) {
      input.addEventListener("keydown", (e) => {
        e.stopPropagation();
        if (e.key === "Enter") { e.preventDefault(); (input === ui.why ? learn : relearn)(); }
        else if (e.key === "Escape") { e.preventDefault(); input.blur(); }
      });
    }
    const learn = () => { const text = clean(ui.why.value); ui.why.value = ""; send({ kind: "teach_why", text }); };
    const relearn = () => { const text = clean(ui["edit-in"].value); editing = false; ui["edit-in"].value = ""; send({ kind: "teach_edit", text }); paint(); };
    root.querySelector(".learn").addEventListener("click", learn);
    root.querySelector(".skip").addEventListener("click", () => { ui.why.value = ""; send({ kind: "teach_skip" }); });
    root.querySelector(".keep").addEventListener("click", () => send({ kind: "teach_keep" }));
    root.querySelector(".discard").addEventListener("click", () => { editing = false; send({ kind: "teach_discard" }); });
    root.querySelector(".ok").addEventListener("click", () => send({ kind: "teach_discard" }));
    root.querySelector(".edit").addEventListener("click", () => { editing = true; ui["edit-in"].value = view.why_default || ""; paint(); });
    root.querySelector(".cancel").addEventListener("click", () => { editing = false; paint(); });
    ui.relearn = root.querySelector(".relearn");
    ui.relearn.addEventListener("click", relearn);
    ui.toggle.addEventListener("click", () => { open = !open; paint(); });
    ui.cases.addEventListener("change", () => send({ kind: "teach_goto", case: ui.cases.value }));
    ui.list.addEventListener("click", (e) => {
      const b = e.target.closest && e.target.closest("button[data-forget]");
      if (b) send({ kind: "teach_forget", id: b.dataset.forget });
    });
    document.documentElement.appendChild(host);
    paint();
  }

  function paint() {
    if (!ui.card) return;
    const st = view.stage;
    const staged = st !== "idle";
    ui.card.hidden = !staged;
    ui.card.dataset.stage = st;
    ui.lines.replaceChildren(...view.lines.map((t) => {
      const d = document.createElement("div");
      d.className = "line";
      d.textContent = t;
      return d;
    }));
    ui.whyrow.hidden = st !== "why";
    ui.decide.hidden = st !== "learned" || editing;
    ui.editrow.hidden = !(st === "learned" && editing);
    ui.problem.hidden = st !== "problem";
    // The case picker: keep what the person chose unless Python says another case is on screen.
    if (ui.cases.dataset.cases !== view.cases.join("|")) {
      ui.cases.dataset.cases = view.cases.join("|");
      ui.cases.replaceChildren(...view.cases.map((c) => { const o = document.createElement("option"); o.value = o.textContent = c; return o; }));
    }
    if (view.case && ui.cases.value !== view.case) ui.cases.value = view.case;
    ui.toggle.textContent = `Rules (${view.rules.length + view.pinned.length})`;
    ui.toggle.setAttribute("aria-expanded", String(open));
    ui.rules.hidden = !open;
    ui.list.replaceChildren(...view.pinned.map((t) => item({ text: t, pinned: true })), ...view.rules.map((r) => item(r)));
    if (!view.rules.length) ui.list.appendChild(Object.assign(document.createElement("li"), { textContent: "No rules yet. Route a case and tell me why." }));
    ui.notice.textContent = view.notice || "";
    ui.notice.className = "notice " + (view.ok ? "ok" : "err");
    ui.notice.hidden = !view.notice;
  }

  function item(r) {
    const li = document.createElement("li");
    const t = document.createElement("div");
    t.className = "t";
    const main = document.createElement("div");
    if (r.pinned) {
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = "PINNED";
      main.appendChild(tag);
    }
    main.appendChild(document.createTextNode(r.text));
    t.appendChild(main);
    if (!r.pinned) {
      const s = document.createElement("small");
      s.textContent = `${r.support} demo${r.support === 1 ? "" : "s"} (${r.source.join(", ")})` + (r.endorsed ? " · kept" : "");
      t.appendChild(s);
    }
    li.appendChild(t);
    if (!r.pinned) {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.forget = r.id;
      b.textContent = "Forget";
      li.appendChild(b);
    }
    return li;
  }

  window.__teach = {
    render(v) {
      const was = view.stage;
      view = { ...view, ...v };
      if (was !== view.stage) editing = false;
      paint();
    },
    state() {
      return {
        stage: view.stage, card: ui.card && !ui.card.hidden ? ui.lines.textContent : "",
        open, rules: [...(ui.list ? ui.list.querySelectorAll("li") : [])].map((e) => clean(e.textContent)),
        notice: ui.notice && !ui.notice.hidden ? ui.notice.textContent : "",
      };
    },
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
