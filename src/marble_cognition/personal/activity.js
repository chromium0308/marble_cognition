// Tells Marble the person is busy (never what they typed), hands it Ctrl+Z while it has something to undo, and
// Option+L ("do it now").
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
    if (!e.isTrusted || marbles(e) || window.__marbleDetached) return; // detached: `marble --attach` quit
    if (window.__marbleUndoArmed && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "z") {
      e.preventDefault();
      e.stopImmediatePropagation();
      window.__marbleUndoArmed = false;
      send("undo");
      return;
    }
    // Option+L (Alt+L): "do it now". macOS Option changes e.key, so go by the physical key. Not typed, not a user action.
    if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === "KeyL") {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (!e.repeat) send("force");
      return;
    }
    report("key");
  }, true);
  for (const [type, kind] of [["pointerdown", "pointer"], ["input", "input"], ["wheel", "wheel"]]) {
    addEventListener(type, (e) => { if (e.isTrusted && !marbles(e)) report(kind); }, { capture: true, passive: true });
  }
})();
