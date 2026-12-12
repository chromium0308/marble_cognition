// Tells Marble the person is busy (never what they typed), and hands it Ctrl+Z while it has something to undo.
(() => {
  if (window.__marbleActivity) return;
  window.__marbleActivity = true;
  const send = (kind) => { try { window.marblePersonalActivity(kind); } catch (_) {} };
  // Marble marks the element it is acting on: events there are its own, not the person's.
  const marbles = (e) => e.composedPath().some((n) => n.hasAttribute && n.hasAttribute("data-marble-acting"));
  const last = {};
  const report = (kind) => {
    const now = Date.now();
    if (now - (last[kind] || 0) > 100) { last[kind] = now; send(kind); }
  };
  addEventListener("keydown", (e) => {
    if (!e.isTrusted || marbles(e)) return;
    if (window.__marbleUndoArmed && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "z") {
      e.preventDefault();
      e.stopImmediatePropagation();
      window.__marbleUndoArmed = false;
      send("undo");
      return;
    }
    report("key");
  }, true);
  for (const [type, kind] of [["pointerdown", "pointer"], ["input", "input"], ["wheel", "wheel"]]) {
    addEventListener(type, (e) => { if (e.isTrusted && !marbles(e)) report(kind); }, { capture: true, passive: true });
  }
})();
