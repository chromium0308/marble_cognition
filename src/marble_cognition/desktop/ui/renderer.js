// Marble Glass renderer: one window, morphing. Python calls window.marble.render(state); the person's actions go back
// through window.pywebview.api.send (or window.marbleGlass in headless tests). One function per window kind.
// Every string from the desk is set with textContent: what a customer wrote is never markup here.
(() => {
  const stage = document.getElementById("stage");
  let state = { kind: "presence", variant: "dot" };
  let local = null;   // a view the window opened itself: "why" | "dock" | "edit" | "collapsed" | "faded"
  let chip = -1;      // the selected chip on Ask
  let pending = null; // a state held back while the person is typing
  let shownKey = "", hintTimer = 0;

  const send = (msg) => {
    try {
      const api = window.pywebview && window.pywebview.api;
      if (api && api.send) api.send(msg);
      else if (window.marbleGlass) window.marbleGlass(msg);
    } catch (_) {}
  };

  // --- building blocks -----------------------------------------------------------------------------------------------
  const el = (tag, cls, ...children) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    for (const c of children) if (c != null && c !== "") node.append(c);
    return node;
  };
  const SVG = (body, width = 1.8) =>
    `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  const ICONS = {
    close: SVG('<path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/>'),
    tick: SVG('<path d="M3.5 8.5l3 3 6-7"/>', 2),
    ring: SVG('<circle cx="8" cy="8" r="3.2"/>', 1.6),
    halt: SVG('<path d="M5.5 1.8h5l3.7 3.7v5l-3.7 3.7h-5l-3.7-3.7v-5z"/><path d="M6.2 6.2l3.6 3.6M9.8 6.2l-3.6 3.6"/>'),
    warn: SVG('<circle cx="8" cy="8" r="6.2"/><path d="M8 4.8v3.6M8 11h.01"/>'),
    next: SVG('<path d="M6 3.5L10.5 8 6 12.5"/>'),
    inbox: SVG('<path d="M2.5 9.5l1.7-5h7.6l1.7 5v3h-11z"/><path d="M2.5 9.5h3l1 1.5h3l1-1.5h3"/>', 1.6),
    rules: SVG('<path d="M3 4h10M3 8h10M3 12h6"/>', 1.6),
    trust: SVG('<path d="M8 2l5 2v4c0 3-2.2 5-5 6-2.8-1-5-3-5-6V4z"/>', 1.6),
    pause: SVG('<path d="M6 4v8M10 4v8"/>', 1.6),
    forget: SVG('<path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5"/>', 1.6),
    play: SVG('<path d="M5.5 3.8l6.5 4.2-6.5 4.2z"/>', 1.6),
  };
  const icon = (name, cls) => {
    const s = el("span", cls);
    s.innerHTML = ICONS[name]; // constants above only
    return s;
  };
  // Case ids and "740 / 600" style amounts in mono, so they can be scanned.
  const rich = (node, text) => {
    String(text || "").split(/((?:INV|P|E)-\d+|\d+(?:\.\d+)?\s\/\s\d+(?:\.\d+)?)/).forEach((part, i) => {
      if (part) node.append(i % 2 ? el("span", "mono mg-ink", part) : part);
    });
    return node;
  };
  const p = (cls, text) => rich(el("p", cls), text);
  const kbd = (key) => el("span", "mg-kbd", key);
  const button = (label, { cls = "", key = "", primary = false, name = "", act } = {}) => {
    const b = el("button", ("mg-btn " + cls + (primary ? " primary" : "")).trim(), label);
    b.type = "button";
    if (key) b.append(" ", kbd(key));
    if (primary) b.dataset.primary = "1";
    if (name) b.setAttribute("aria-label", name);
    b.addEventListener("click", act);
    return b;
  };
  const iconButton = (name, label, act, cls = "") => {
    const b = el("button", ("mg-icon " + cls).trim());
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.title = label;
    b.innerHTML = ICONS[name];
    b.addEventListener("click", act);
    return b;
  };
  const tag = (text, cls = "") => el("span", ("mg-tag " + cls).trim(), text);
  const orb = (cls = "") => el("span", ("mg-orb " + cls).trim());
  const win = (size, ...children) => el("div", ("mg-win mg-glass " + size).trim(), ...children);
  const head = (orbCls, eyebrow, caseId, dismiss) => {
    const cap = el("span", "caption", eyebrow);
    cap.title = "Why? (?)";
    cap.addEventListener("click", toggleWhy);
    return el("div", "mg-head", orb(orbCls), el("span", "grow", cap),
      caseId ? el("span", "mg-meta", caseId) : null, dismiss ? iconButton("close", "Dismiss", dismiss) : null);
  };
  const actions = (...children) => el("div", "mg-actions", ...children);
  const grow = () => el("span", "grow");
  const field = (placeholder, value, submit, changed) => {
    const input = el("input", "mg-input");
    input.type = "text";
    input.placeholder = placeholder;
    input.setAttribute("aria-label", placeholder);
    input.value = value || "";
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); submit(); }
    });
    if (changed) input.addEventListener("input", changed);
    input.addEventListener("blur", () => setTimeout(flush, 0));
    return input;
  };
  const list = (rows, draw) => {
    const ul = el("ul", "mg-list");
    for (const r of rows) ul.append(draw(r));
    return ul;
  };
  const stepRow = (r) => {
    const mark = r.state === "done" ? icon("tick", "mg-ico ok")
      : r.state === "now" && !r.who ? el("span", "mg-ico", el("span", "mg-spin")) : icon("ring", "mg-ico dim");
    return el("li", r.state, mark, rich(el("span", "grow"), r.text), r.case ? el("span", "mono", r.case) : null,
      r.who ? el("span", "mg-muted mg-who", r.who) : null);
  };
  const noteRow = (r) =>
    el("li", "", icon(r.icon === "ok" ? "tick" : r.icon, "mg-ico " + r.icon), rich(el("span", "grow"), r.text),
      r.case ? el("span", "mono", r.case) : null,
      r.button ? button(r.button, { cls: r.icon === "halt" ? "sm" : "sm ghost", act: () => send({ kind: r.act }) }) : null);
  const simple = (kind) => () => send({ kind });
  // Lychee's LLM ladder (opt-in): what this step cost, e.g. "0 tokens" or "~312 tokens · gpt-4.1-mini via Leash".
  // Absent when the ladder is off, so the window is exactly as before.
  const meter = (s, cls = "") => s.tokens ? el("span", ("mg-tokens mono " + cls).trim(), s.tokens) : null;
  // A Lychee pull request's diff: "Title: (empty) → value", "click: Labels".
  const diff = (rows) => rows && rows.length ? el("div", "mg-raised mg-diff", ...rows.map((d) =>
    el("p", "mg-small mono", el("span", "mg-muted", d.field + ": "), d.before ? el("span", "mg-muted", d.before + " → ") : null,
      el("span", "mg-ink", d.after)))) : null;

  // --- one function per window kind ----------------------------------------------------------------------------------
  const kinds = {
    presence(s) {
      if (s.variant === "pill" && local !== "collapsed") {
        const open = iconButton("next", "Open (Tab)", simple("open_pill"), "on");
        open.dataset.primary = "1";
        const pill = el("div", "mg-pill mg-glass", orb("lg"),
          el("span", "two", el("span", "label", s.title), el("span", "mg-muted", s.sub)), open);
        return { node: pill, dismiss: () => setLocal("collapsed") };
      }
      const dot = el("div", "mg-pill mg-glass dot" + (s.leash ? " offline" : ""), s.paused ? icon("pause") : orb("quiet"),
        s.leash ? icon("warn", "mg-ico caution") : null);
      dot.setAttribute("role", "button");
      dot.setAttribute("aria-label", (s.paused ? "Lychee is paused" : "Lychee is watching") + (s.leash ? " · " + s.leash : ""));
      if (s.leash) dot.title = s.leash;
      dot.addEventListener("click", () => setLocal("dock"));
      return { node: dot };
    },

    hint(s) {
      if (local === "faded") return kinds.presence({ variant: "dot" });
      return { node: el("div", "mg-line mg-glass", orb("quiet"), rich(el("span"), s.text), meter(s)), dismiss: () => setLocal("faded") };
    },

    offer(s) {
      const dismiss = simple("dismiss");
      const quote = s.quote
        ? el("div", "mg-raised", el("p", "mg-quote", s.quote), p("mg-muted mg-reason", s.why)) : p("body", s.why);
      return {
        dismiss,
        node: win("", head("", s.caption, s.case, dismiss), p("title", s.title), quote, diff(s.diff),
          actions(button(s.accept, { primary: true, key: "Tab", act: simple("accept") }),
            button(s.dismiss_label || "Not now", { cls: "ghost", key: "Esc", act: dismiss }), grow(), tag(s.tag, "plain")),
          meter(s, "foot")),
      };
    },

    ask(s) {
      const dismiss = simple("dismiss");
      const chips = el("div", "mg-chips");
      chips.setAttribute("role", "group");
      chips.setAttribute("aria-label", "Choices");
      const input = s.input ? field("Or tell me the rule in your words", "", () => submit(), () => refresh()) : null;
      const go = button(s.accept, { primary: true, act: () => submit() });
      const answer = () => (input && input.value.trim()) || (chip >= 0 && s.chips[chip] ? s.chips[chip].send : "");
      const refresh = () => {
        go.disabled = !answer();
        [...chips.children].forEach((c, i) => c.setAttribute("aria-pressed", String(i === chip)));
      };
      const submit = () => {
        const text = answer();
        if (!text) return;
        if (input) { input.value = ""; input.blur(); }
        send({ kind: "answer", text });
      };
      s.chips.forEach((c, i) => {
        const b = el("button", "mg-chip", c.label);
        b.type = "button";
        b.addEventListener("click", () => { chip = i; refresh(); });
        chips.append(b);
      });
      refresh();
      return {
        dismiss,
        node: win("", head("caution", s.caption, s.case, dismiss), p("title", s.title), p("body", s.body), chips, input,
          actions(go, button("Skip", { cls: "ghost", key: "Esc", act: dismiss }), grow(), tag(s.tag, "caution")), meter(s, "foot")),
      };
    },

    run(s) {
      const bar = el("i");
      bar.style.width = s.progress + "%";
      const pause = simple("pause");
      return {
        dismiss: pause,
        node: win("md",
          el("div", "mg-head", orb(), el("span", "grow", el("span", "caption", s.caption)), el("span", "mg-meta", s.elapsed),
            iconButton("close", "Dismiss", pause)),
          p("title", s.title), el("div", "mg-bar", bar),
          s.more ? p("mg-muted mg-small", `+${s.more} done`) : null, list(s.rows, stepRow), el("hr", "mg-divider"),
          actions(el("span", "mg-muted grow mg-small", s.footer), button("Pause", { cls: "sm", act: pause }))),
      };
    },

    undo(s) {
      let mark = s.busy ? el("span", "mg-spin") : icon("tick", "mg-ico ok");
      if (s.can_undo) {
        mark = document.createElement("span");
        mark.innerHTML = '<svg class="mg-ring" viewBox="0 0 22 22"><circle class="t" cx="11" cy="11" r="9"/>' +
          '<circle class="v" cx="11" cy="11" r="9" stroke-dasharray="56.5"/></svg>';
        const v = mark.querySelector(".v");
        const total = s.seconds * 1000;
        v.animate([{ strokeDashoffset: 0 }, { strokeDashoffset: 56.5 }],
          { duration: total, delay: -(total - s.remaining_ms), fill: "forwards" });
      }
      return {
        node: el("div", "mg-pill mg-glass toast", mark,
          el("span", "two", rich(el("span", "label"), s.text), s.case ? el("span", "mg-muted mono", s.case) : null, meter(s)),
          s.can_undo ? button(s.undo_label || "Undo", { cls: "sm", key: "Ctrl+Z", act: simple("undo") }) : null),
      };
    },

    stop(s) {
      const later = simple("dismiss");
      return {
        dismiss: later,
        node: win("", head("stop", "Stopped", s.case, later), p("title", s.title),
          s.quote ? el("div", "mg-raised", el("p", "mg-quote", s.quote)) : null, p("body", s.body),
          actions(button(s.open_label || "Open case", { act: simple("open_case") }),
            button("Later", { cls: "ghost", act: later }), grow(),
            tag(s.tag, "stop")), meter(s, "foot")),
      };
    },

    welcome_back(s) {
      const keep = simple("keep_all");
      const stat = (n, label, on) => el("div", "mg-stat" + (on ? " on" : ""), el("span", "stat", String(n)), el("span", "label", label));
      return {
        dismiss: keep,
        node: win("lg solid", head("", s.caption, "", keep), p("title", s.title),
          el("div", "mg-stats", stat(s.stats.done, "Done"), stat(s.stats.needs, "Needs you", s.stats.needs > 0),
            stat(s.stats.left, "Left alone")),
          list(s.rows, noteRow), s.more ? p("mg-muted mg-small", `+${s.more} more`) : null,
          actions(button(s.accept, { primary: true, key: "Tab", act: keep }),
            s.open_case ? button(`Open ${s.open_case}`, { act: simple("close_local") }) : null)),
      };
    },

    teach(s) {
      const discard = simple("teach_discard");
      const cancel = () => { setLocal(null); flush(); };  // Esc / Cancel leaves the rewording, not the rule
      const parts = [head("", s.caption, s.case, discard), p("title", s.title)];
      if (s.stage === "why") {
        const input = field(s.placeholder, "", () => learn());
        const learn = () => { send({ kind: "teach_why", text: input.value.trim() }); input.value = ""; input.blur(); };
        parts.push(input, actions(button("Learn", { primary: true, key: "Tab", act: learn }),
          button("Skip", { cls: "ghost", act: simple("teach_skip") })));
      } else if (s.stage === "thinking") {
        parts.push(el("span", "mg-spin"));
      } else if (s.stage === "problem") {
        parts.push(list(s.rows, noteRow), actions(button("OK", { primary: true, key: "Tab", act: discard })));
      } else {
        parts.push(el("div", "mg-raised", el("p", "mg-ink", s.rule)), list(s.rows, noteRow));
        if (local === "edit") {
          const input = field("Say it again in one sentence", s.edit_default, () => relearn());
          const relearn = () => {
            const text = input.value.trim();
            input.value = ""; input.blur();
            local = null;
            send({ kind: "teach_edit", text });
          };
          parts.push(input, actions(button("Relearn", { primary: true, act: relearn }),
            button("Cancel", { cls: "ghost", act: cancel })));
        } else {
          parts.push(actions(button("Use this rule", { primary: true, key: "Tab", act: simple("teach_keep") }),
            button("Not quite", { cls: "ghost", act: () => setLocal("edit") }), grow(), tag(s.tag, "caution")));
        }
      }
      return { dismiss: s.stage === "learned" && local === "edit" ? cancel : discard, node: win("md", ...parts) };
    },

    finish_for_you(s) {
      const choose = (choice) => () => send({ kind: "review", choice });
      const diff = s.diff.length
        ? el("div", "mg-raised", ...s.diff.map((d) => p("mg-muted mg-small", `${d.field}: ${d.before} → ${d.after}`))) : null;
      return {
        dismiss: choose("close"),
        node: win("md", head(s.question ? "caution" : "", s.caption, s.case, choose("close")), p("title", s.title),
          list(s.rows, stepRow), diff, s.checks.length ? list(s.checks.map((c) => ({ icon: "warn", text: c.text })), noteRow) : null,
          p("body mg-small", s.question || s.provenance),
          actions(...s.buttons.map((b) => button(b.label, {
            primary: !!b.primary, key: b.primary ? "Tab" : "", cls: b.primary ? "" : "ghost", act: choose(b.choice),
          })))),
      };
    },

    // `marble` only: what was learned, with Forget per routine, Pause and Forget everything.
    learned(s) {
      const done = simple("keep_all");
      const row = (r) => el("li", "", icon("rules", "mg-ico dim"), el("span", "grow", r.text),
        el("span", "mg-meta", "×" + r.count), tag(r.badge, "plain"),
        button("Forget", { cls: "sm ghost", name: "Forget " + r.text, act: () => send({ kind: "forget", id: r.id }) }));
      const rows = list(s.rows, row);
      rows.classList.add("scroll");
      // git's main: everything the person did ("you") and Lychee's pull requests they merged and kept.
      const mainRows = s.main && s.main.length ? list(s.main, (m) => el("li", "", icon("tick", "mg-ico ok"),
        el("span", "grow", m.text), m.who ? tag(m.who, "plain") : null,
        m.tokens ? el("span", "mg-tokens mono", m.tokens) : null)) : null;
      if (mainRows) mainRows.classList.add("scroll");
      const main = mainRows ? [p("mg-muted mg-small", "main: everything you did or merged"), mainRows] : [];
      const foot = s.confirm
        ? [p("body", "Forget every routine, everything watched and all trust? Your Chrome sign-ins stay."),
          actions(button("Yes, forget everything", { act: simple("forget_all_confirm") }),
            button("Cancel", { cls: "ghost", act: done }))]
        : [actions(button("Done", { primary: true, key: "Tab", act: done }),
          button(s.paused ? "Resume" : "Pause", { cls: "ghost", act: simple(s.paused ? "resume" : "pause") }), grow(),
          button("Forget everything", { cls: "ghost", act: simple("forget_all") }))];
      return { dismiss: done,
        node: win("lg solid", head("", "What Lychee learned", "", done), p("title", s.title), rows, ...main,
          s.leash ? p("mg-muted mg-small", s.leash) : null, ...foot) };
    },

    why(w) {
      const close = () => setLocal(null);
      const ladder = el("div", "mg-ladder", ...["Ask", "Offer", "Do"].map((name, i) =>
        el("span", [i <= w.rung ? "on" : "", i === w.rung ? "here" : ""].join(" ").trim(), name)));
      return {
        dismiss: close,
        node: win("md", head("", "Why", w.case, close), p("title", w.title), ladder, p("body", w.text),
          w.reason ? el("div", "mg-raised", p("mg-muted mg-small", w.reason)) : null,
          w.rows.length ? list(w.rows, (r) => el("li", "", tag(r.badge, "plain"), rich(el("span", "grow"), r.text),
            el("span", "mg-meta", r.progress))) : null,
          p("body mg-small", w.guardrail), actions(grow(), tag(w.tag, "plain"))),
      };
    },

    dock(s) {
      const close = () => setLocal(null);
      const seg = el("span", "seg", orb(s.paused ? "quiet" : ""), s.paused ? "Paused" : "Away mode");
      seg.addEventListener("click", close);
      const say = (kind) => () => { close(); send({ kind }); };
      const items = s.personal
        ? [iconButton("rules", "What Lychee learned", say("learned")),
          iconButton("forget", "Forget everything", say("forget_all"))]
        : [iconButton("inbox", "Inbox", say("open_pill")),
          iconButton("rules", "Rules", () => setLocal("why")), iconButton("trust", "Trust", () => setLocal("why"))];
      if (s.leash) seg.append(" · " + s.leash);
      return {
        dismiss: close,
        node: el("div", "mg-dock mg-glass", seg, ...items,
          iconButton(s.paused ? "play" : "pause", s.paused ? "Resume" : "Pause", () => {
            send({ kind: s.paused ? "resume" : "pause" });
            state = { ...state, paused: !s.paused };
            paint();
          }),
          iconButton("close", "Quit", simple("quit"))),
      };
    },
  };

  // --- painting ------------------------------------------------------------------------------------------------------
  let current = {};
  function view() {
    if (local === "why") return kinds.why(state.explain || EMPTY_WHY);
    if (local === "dock") return kinds.dock(state);
    return (kinds[state.kind] || kinds.presence)(state);
  }

  function paint() {
    current = view();
    stage.replaceChildren(current.node);
    clearTimeout(hintTimer);
    if (state.kind === "hint" && !local) hintTimer = setTimeout(() => setLocal("faded"), 6000);
    // Report the shape once it has been drawn (two frames): only then does the host size the OS window to it and
    // round its corners, so no frame shows the new size with the old shape.
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const node = stage.firstElementChild;
      if (!node) return;
      const box = node.getBoundingClientRect();
      const w = Math.ceil(box.width), h = Math.ceil(box.height);
      const r = Math.min(parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0, h / 2, w / 2);
      send({ kind: "size", w, h, r });
    }));
  }

  const EMPTY_WHY = { title: "Nothing to explain yet", rung: 0, text: "I'm watching.", reason: "", rows: [],
    guardrail: "", tag: "Your trust", case: "" };

  function setLocal(next) {
    local = next;
    paint();
  }
  function toggleWhy() {
    setLocal(local === "why" ? null : "why");
    if (local === "why") send({ kind: "why", open: true });
  }

  // What would look different: the ring's remaining time alone must not repaint (it would restart the animation).
  const keyOf = (s) => JSON.stringify({ ...s, remaining_ms: undefined });
  const identity = (s) => [s.kind, s.case || "", s.stage || "", s.variant || "", s.kind === "hint" ? s.text : ""].join("|");
  const typing = () => {
    const input = stage.querySelector("input");
    return !!input && (document.activeElement === input || input.value !== "");
  };

  function apply(next) {
    const key = keyOf(next);
    if (key === shownKey) return;
    if (identity(next) !== identity(state)) { local = null; chip = -1; }
    if (next.kind !== state.kind || next.case !== state.case) chip = -1;
    state = next;
    shownKey = key;
    if (chip < 0 && state.chips) chip = state.chips.findIndex((c) => c.selected);
    paint();
  }
  function flush() {
    if (pending && !typing()) { const next = pending; pending = null; apply(next); }
  }

  document.addEventListener("keydown", (e) => {
    const inField = document.activeElement && document.activeElement.tagName === "INPUT";
    const primary = stage.querySelector("[data-primary]");
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === "z" || e.key === "Z")) {
      if (!inField && state.kind === "undo" && state.can_undo) { e.preventDefault(); send({ kind: "undo" }); }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Tab" && !e.shiftKey && !inField && primary && !primary.disabled) {
      e.preventDefault();
      primary.click();
    } else if (e.key === "Escape") {
      e.preventDefault();
      const input = stage.querySelector("input");
      if (inField && input.value && local !== "edit") { input.value = ""; input.blur(); }
      else if (current.dismiss) current.dismiss();
    } else if (e.key === "?" && !inField) {
      e.preventDefault();
      toggleWhy();
    } else if (state.kind === "hint" && !local) {
      setLocal("faded");
    }
  });
  // Clicking a button never leaves it focused, so the next Tab is still "accept".
  stage.addEventListener("mouseup", () => {
    if (document.activeElement && document.activeElement.tagName === "BUTTON") document.activeElement.blur();
  });

  window.marble = {
    render(next) {
      if (typing()) { pending = next; return; }  // never repaint under the person's words
      pending = null;
      apply(next);
    },
    toggleWhy,
    setGlass() {
      document.body.classList.add("host");  // inside the OS window: the no-blur fill, no outer shadow
    },
    resize: () => paint(),
    state: () => ({ state, local }),
  };
  window.addEventListener("pywebviewready", () => paint());
  paint();
})();
