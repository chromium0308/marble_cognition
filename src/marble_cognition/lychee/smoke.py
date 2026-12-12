"""The end-to-end story, headless: a person demonstrates the task once, Lychee notices, asks, previews, files, undoes.

Playwright plays the person (real clicks, real typing on the real overlay); Lychee's runtime runs exactly as it does
in `uv run lychee`. Used by `uv run lychee --smoke` and by tests/test_lychee_runtime.py.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable

from playwright.sync_api import sync_playwright

from .app import close_browser, launch, load_recipes, open_desks
from .overlay import overlay_state
from .recipe import RecipeStore
from .runtime import OUT, SEEDS, LycheeRuntime

BROWSE = "https://northwind.jira.test/browse/"


class StepFailed(AssertionError):
    pass


def check(cond: bool, detail: str) -> None:
    if not cond:
        raise StepFailed(detail)


class Story:
    def __init__(self, rt: LycheeRuntime, out: Path, tag: str, emit: Callable[[bool, str, str], None]):
        self.rt, self.out, self.tag, self.emit = rt, out, tag, emit
        self.slack, self.jira = rt.slack, rt.jira

    # -- helpers -----------------------------------------------------------------------------------------------------
    def settle(self, s: float = 0.3) -> None:
        self.rt.run(timeout_s=s)

    def wait(self, cond: Callable[[], bool], timeout_s: float = 10.0) -> bool:
        return self.rt.run(until=cond, timeout_s=timeout_s)

    def state(self, page=None) -> dict:
        return overlay_state(page or self.slack) or {}

    def shot(self, name: str) -> None:
        try:
            self.slack.screenshot(path=str(self.out / f"smoke-{self.tag}{name}.png"))
        except Exception:
            pass

    def btn(self, page, name: str):
        return page.get_by_role("button", name=name, exact=True)

    def issues(self) -> list[dict]:
        return self.jira.evaluate("window.__jira.issues()")

    def replies(self, msg_id: str) -> list[dict]:
        return self.slack.evaluate("id => window.__slack.replies(id)", msg_id)

    def step(self, name: str, fn: Callable[[], str]) -> None:
        t0 = time.monotonic()
        try:
            detail = fn()
        except Exception as e:  # StepFailed, a Playwright timeout, ...
            self.emit(False, name, f"{type(e).__name__}: {e}")
            raise
        self.emit(True, name, f"{detail} [{time.monotonic() - t0:.1f} s]")

    def deliver(self) -> str:
        before = set(m["id"] for m in self.slack.evaluate("window.__slack.messages()"))
        self.btn(self.slack, "Deliver next message").click()
        self.settle(0.2)
        new = [m["id"] for m in self.slack.evaluate("window.__slack.messages()") if m["id"] not in before]
        check(len(new) == 1, f"expected one new message, got {new}")
        return new[0]

    # -- a) the person does it once ------------------------------------------------------------------------------------
    def demonstrate(self, msg_id: str = "M-2") -> str:
        rt, s, j = self.rt, self.slack, self.jira
        self.btn(s, f"Open thread {msg_id}").click()
        self.settle(0.3)
        self.btn(s, f"Copy link {msg_id}").click()
        self.settle(0.2)
        link = s.evaluate("window.__slack.clipboard")
        self.btn(j, "Create issue").click()
        j.get_by_label("Summary", exact=True).fill("Checkout button does nothing on Safari")
        j.get_by_label("Steps to reproduce", exact=True).fill(
            "1. Add any item to the cart\n2. Click Checkout\n3. Nothing happens. Worked yesterday")
        j.get_by_label("Component", exact=True).select_option("Checkout")
        j.get_by_label("Labels", exact=True).fill("safari, regression")
        j.get_by_label("Priority", exact=True).select_option("P2")
        j.get_by_label("Slack link", exact=True).fill(link)
        self.settle(0.3)
        self.btn(j, "Create").click()
        j.locator("#toast").wait_for(state="visible")
        key = (j.locator("#toast strong").inner_text()).split()[-1]
        self.settle(0.4)
        s.get_by_label("Reply", exact=True).fill(f"Filed {key}: {BROWSE}{key}")
        self.btn(s, "Send reply").click()
        check(self.wait(lambda: bool(rt.learned), 8), "no recipe was learned after the reply was sent")
        rec = rt.learned[-1]["recipe"]
        ok, text = rt.last_validation or (False, "validation did not run")
        check(ok, f"rollout does not validate: {text}")
        check(rec.ticket == key and rec.fields["priority"] == "P2" and rec.fields["component"] == "Checkout",
              f"recipe has the wrong fields: {rec.ticket} {rec.fields}")
        check(any(p.name == f"{rec.recipe_id}.json" for p in rt.learned[-1]["paths"]), "rollout file not saved")
        self.settle(0.3)
        st = self.state()
        check("Learned: Slack bug → SHOP ticket (from 1 demonstration)" in st.get("status", ""),
              f"no 'Learned' line on the card: {st.get('status')!r}")
        self.shot("a-learned")
        return f"{key} filed by hand -> recipe {rec.recipe_id}; validator: {text}; card: {st['status']!r}"

    # -- b) the next bug arrives; Lychee waits for the person to stop typing ----------------------------------------------
    def notice(self, past: str) -> str:
        rt, s = self.rt, self.slack
        mid = self.deliver()
        self.btn(s, f"Open thread {mid}").click()
        s.get_by_label("Reply", exact=True).click()
        s.keyboard.type("checking the repro on my machine")
        self.settle(1.2)
        check(rt.mode == "silent", f"offered while the person is typing (mode {rt.mode}: {rt.reason})")
        reason = rt.reason
        check("Learned" not in self.state()["status"], f"'Learned' still on the card in the next scene: {self.state()['status']!r}")
        # the caret is in a text field: "?" would type, Ctrl+/ opens the why panel without typing anything
        typed = s.get_by_label("Reply", exact=True).input_value()
        s.keyboard.press("Control+/")
        self.settle(0.3)
        st = self.state()
        check(st["why"] and "text field" in st["whyText"], f"Ctrl+/ in a text field did not show why: {st['whyText']!r}")
        check(s.get_by_label("Reply", exact=True).input_value() == typed, "Ctrl+/ typed into the field")
        s.keyboard.press("Control+/")
        check(not self.state()["why"], "Ctrl+/ did not close the why panel")
        s.get_by_label("Reply", exact=True).fill("")
        s.locator("#thread-root").click()  # blur: the caret leaves the field
        self.settle(0.8)
        check(rt.mode == "silent", f"offered 1 s after typing (mode {rt.mode}: {rt.reason})")
        t0 = time.monotonic()
        check(self.wait(lambda: rt.mode == "offer", 10), f"no offer after the person paused (last: {rt.reason})")
        st = self.state()
        check(st["visible"] and st["chip"] == "Tab to file this as a bug", f"offer chip is {st['chip']!r}")
        check(st["sub"].startswith(f"Matched to {past}"), f"headline is {st['sub']!r}, wanted 'Matched to {past}…'")
        self.shot("b-offer")
        return f"silent while typing ({reason!r}); then offer at {time.monotonic() - t0:.1f} s: {st['chip']!r} / {st['sub']!r}"

    # -- c) ask, preview, file ---------------------------------------------------------------------------------------------
    def accept_and_file(self, mid: str, answer_key: str, priority: str, labels: tuple[str, ...]) -> str:
        rt, s = self.rt, self.slack
        s.keyboard.press("Tab")
        check(self.wait(lambda: rt.mode == "ask", 5), f"Tab did not open a question (mode {rt.mode})")
        asked, question, counts = [], "", ""
        for _ in range(4):  # any number of questions, one key per option; never a guess
            st = self.state()
            if st["mode"] != "ask":
                break
            chip = st["chip"]
            check(st["hint"].startswith("Press 1–"), f"no key hint: {st['hint']!r}")
            if "P1 or P2?" in chip:
                check(st["options"] == ["P1", "P2"], f"unexpected options {st['options']}")
                key = answer_key
                question, counts = chip, st["sub"]
                asked.append("priority")
            elif chip.startswith("Add label"):
                check(st["options"][-1] == "(no labels)" and labels[0] in st["options"], f"labels question has {st['options']}")
                key = str(st["options"].index(labels[0]) + 1)
                asked.append("labels")
            else:
                raise StepFailed(f"unexpected question {chip!r} {st['options']}")
            self.shot(f"c-ask-{asked[-1]}")
            s.keyboard.press(key)
            check(self.wait(lambda: rt.mode == "preview" or (rt.mode == "ask" and self.state()["chip"] != chip), 5),
                  f"answer {key} did not lead on (mode {rt.mode})")
        check("priority" in asked, f"priority was never asked: {asked}")
        check(self.wait(lambda: rt.mode == "preview", 5), f"answers did not lead to a preview (mode {rt.mode})")
        st = self.state()
        rows = dict(st["fields"])
        for label in ("Summary", "Steps to reproduce", "Component", "Labels", "Priority", "Slack link", f"Reply in {mid}"):
            check(label in rows, f"preview is missing {label}: {list(rows)}")
        check(rows["Priority"] == priority and rows["Component"] == "Checkout", f"preview has {rows}")
        check(st["hint"] == "Tab to file, Esc to cancel", f"preview hint is {st['hint']!r}")
        check(rows[f"Reply in {mid}"].startswith("Filed SHOP-<n>: https://northwind.jira.test/browse/SHOP-<n>"), f"reply text not previewed: {rows}")
        check(not st["clipped"], "the preview card scrolls: the reply row is below the fold")
        box = self.slack.evaluate("() => { const r = document.querySelector('lychee-overlay').getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; }")
        check(box[0] >= 0 and box[1] <= box[2], f"the preview card is not fully inside the window: {box}")
        self.shot("c-preview")
        # the Slack reply is a SEPARATE confirmation: Tab files Jira only, the card then shows the real key and the reply text
        s.keyboard.press("Tab")
        check(self.wait(lambda: rt.mode == "reply", 20), f"Tab on the preview did not lead to the reply confirmation (mode {rt.mode}, {rt.errors})")
        key = rt.flow.ticket
        check(any(i["key"] == key for i in self.issues()), f"{key} is not in the Jira list after the first Tab")
        check(not any(key in x["text"] for x in self.replies(mid)), "the reply was sent before its own confirmation")
        self.settle(0.2)
        st = self.state()
        check(st["chip"] == f"Filed {key}. Reply in thread {mid}?" and f"Filed {key}: {BROWSE}{key}" in st["sub"], f"reply card: {st['chip']!r} / {st['sub']!r}")
        check(st["hint"] == "Tab to send the reply, Esc to skip", f"reply hint {st['hint']!r}")
        self.shot("c-reply")
        s.keyboard.press("Tab")
        check(self.wait(lambda: len(rt.results) > self._n_results, 20), "nothing was sent after the second Tab")
        r = rt.results[-1]
        check(r.ok, f"filing failed: {r.message}")
        issue = next((i for i in self.issues() if i["key"] == r.ticket), None)
        check(issue is not None, f"{r.ticket} is not in the Jira list")
        check(issue["component"] == "Checkout", f"component {issue['component']!r}")
        check(all(lab in issue["labels"] for lab in labels), f"labels {issue['labels']} lack {labels}")
        check(issue["priority"] == priority, f"priority {issue['priority']!r}, chose {priority}")
        permalink = next(m["permalink"] for m in s.evaluate("window.__slack.messages()") if m["id"] == mid)
        check(issue["link"] == permalink, f"Slack link {issue['link']!r} != {permalink!r}")
        reps = self.replies(mid)
        check(any(f"{BROWSE}{r.ticket}" in x["text"] and r.ticket in x["text"] for x in reps), f"no reply with {r.ticket}: {reps}")
        self.settle(0.3)
        st = self.state()
        check(st["status"] == f"Filed {r.ticket} · replied in thread" and st["undo"] > 0, f"card shows {st['status']!r}, undo {st['undo']}")
        shown = float(st["sub"].removeprefix("Done in ").removesuffix(" s"))
        check(shown >= round(r.elapsed_s, 1) - 0.05 and shown > 0, f"'Done in' shows {st['sub']!r} but the run took {r.elapsed_s:.2f} s")
        self.shot("c-done")
        return (f"asked {asked}: {question!r} ({counts}) -> {answer_key} = {priority}; preview of 7 rows; Tab -> {r.ticket} filed "
                f"(Checkout, {issue['labels']}, {priority}); card asks 'Reply in thread {mid}?'; Tab -> reply sent; card: {st['status']!r} {st['sub']!r}, Undo ({st['undo']} s)")

    def file(self, mid: str, answer_key: str, priority: str, labels: tuple[str, ...]) -> str:
        self._n_results = len(self.rt.results)
        return self.accept_and_file(mid, answer_key, priority, labels)

    # -- d) undo ------------------------------------------------------------------------------------------------------
    def undo(self, mid: str) -> str:
        rt, s = self.rt, self.slack
        r = rt.results[-1]
        check(self.state()["undo"] > 0, "the undo window is not open")
        s.keyboard.press("u")
        check(self.wait(lambda: rt.undo_info is None and rt.mode != "working", 10), "undo did not finish")
        check(all(i["key"] != r.ticket for i in self.issues()), f"{r.ticket} is still listed")
        check(not any(x["id"] == r.reply_id for x in self.replies(mid)), "the reply is still in the thread")
        return f"u -> reply {r.reply_id} and {r.ticket} deleted via their buttons; card: {self.state()['status']!r}"

    # -- d3) skip the reply: the ticket stays, undo deletes just the ticket (clicked, not typed) -----------------------------
    def skip_reply(self) -> str:
        rt, s = self.rt, self.slack
        check(self.wait(lambda: rt.undo_info is None, 7), "the undo window never closed")
        mid = s.evaluate("window.__slack.post({author: 'Ines Duarte', text: 'Checkout button does nothing on Edge since this morning. "
                         "Steps: 1) add any item to the cart 2) click Checkout 3) nothing happens. Worked yesterday.'})")
        check(self.wait(lambda: rt.mode == "offer" and rt.focus == mid, 12), f"no offer for the new bug {mid} (last: {rt.reason})")
        n0 = len(rt.results)
        s.keyboard.press("Tab")
        check(self.wait(lambda: rt.mode == "ask", 5), f"Tab did not open a question (mode {rt.mode})")
        for _ in range(4):
            if rt.mode != "ask":
                break
            s.keyboard.press("1")
            self.settle(0.3)
        check(self.wait(lambda: rt.mode == "preview", 5), f"no preview (mode {rt.mode})")
        s.keyboard.press("Tab")
        check(self.wait(lambda: rt.mode == "reply", 20), f"no reply confirmation (mode {rt.mode}, {rt.errors})")
        key = rt.flow.ticket
        s.keyboard.press("Escape")
        check(self.wait(lambda: len(rt.results) > n0, 5), "Esc on the reply card did not finish the flow")
        self.settle(0.3)
        check(any(i["key"] == key for i in self.issues()), f"{key} vanished although the person only skipped the reply")
        check(not any(key in x["text"] for x in self.replies(mid)), "a reply was sent although the person skipped it")
        st = self.state()
        check("reply skipped" in st["status"] and st["undo"] > 0, f"card after Esc: {st['status']!r}, undo {st['undo']}")
        self.shot("d3-skipped")
        s.locator("lychee-overlay").get_by_role("button", name="Undo").click()  # the clickable Undo
        check(self.wait(lambda: rt.undo_info is None and rt.mode != "working", 10), "undo did not finish")
        check(all(i["key"] != key for i in self.issues()), f"{key} is still listed after Undo")
        return f"{mid}: Tab -> {key} filed; card asked about the reply; Esc -> no reply, {key} stays, Undo button deleted it"

    # -- d4) the caret is the person's: an offer never takes it, typing lands in the Reply box, the buttons still work -----------
    def caret_safe(self) -> str:
        rt, s = self.rt, self.slack
        check(self.wait(lambda: rt.undo_info is None, 7), "the undo window never closed")
        check(self.wait(lambda: not self.state()["status"], 8), "the last scene's status line never cleared")
        bug = ("Checkout button does nothing on Edge since this morning. Steps: 1) add any item to the cart 2) click Checkout "
               "3) nothing happens. Worked yesterday.")
        reply = s.get_by_label("Reply", exact=True)
        focused = lambda: s.evaluate("document.activeElement && document.activeElement.id")  # noqa: E731
        mid = s.evaluate("t => window.__slack.post({author: 'Ines Duarte', text: t})", bug)
        self.btn(s, f"Open thread {mid}").click()  # the desk puts the caret in Reply by itself
        check(focused() == "reply-text", f"the desk did not focus Reply: {focused()!r}")
        check(self.wait(lambda: rt.mode == "offer" and rt.focus == mid, 12), f"no offer for {mid} (last: {rt.reason})")
        check(focused() == "reply-text", f"the offer took the caret out of Reply: focus is {focused()!r}")
        st = self.state()
        check("text box" in st["note"], f"the card does not say a text box has the keyboard: {st['note']!r}")
        check("Review" in st["buttons"] and "Dismiss" in st["buttons"], f"offer has no buttons: {st['buttons']}")
        self.shot("d4-offer-caret")
        s.keyboard.type("thanks")  # S-1: the person types straight away
        self.settle(0.4)
        check(reply.input_value() == "thanks", f"typing after the offer painted went elsewhere: Reply is {reply.input_value()!r}")
        check(rt.flow is None and focused() == "reply-text", "typing in Reply started a flow or moved the caret")
        reply.fill("")
        mid2 = s.evaluate("t => window.__slack.post({author: 'Ines Duarte', text: t})", bug.replace("Edge", "Opera"))
        self.btn(s, f"Open thread {mid2}").click()
        check(self.wait(lambda: rt.mode == "offer" and rt.focus == mid2, 15), f"no offer for {mid2} (last: {rt.reason})")
        check(focused() == "reply-text", f"focus is {focused()!r}")
        self.btn_card("Review").click()  # a click works with the caret in the box, and leaves it there
        check(self.wait(lambda: rt.mode in ("ask", "preview"), 5), f"the Review button did not open the flow (mode {rt.mode})")
        check(focused() == "reply-text", f"clicking the card moved the caret: {focused()!r}")
        check(self.state()["note"] != "" and "Not now" in self.state()["buttons"], f"ask card: {self.state()['note']!r} {self.state()['buttons']}")
        self.btn_card("Not now").click()
        check(self.wait(lambda: rt.flow is None and rt.mode == "silent", 5), f"Not now did not cancel (mode {rt.mode})")
        check(not any(i for i in self.issues() if "Opera" in i.get("summary", "")), "something was filed")
        return f"{mid}: caret stayed in Reply while the offer painted; typed 'thanks' -> Reply has it; {mid2}: Review and Not now clicked with the caret in the box"

    def btn_card(self, name: str):
        return self.slack.locator("lychee-overlay").get_by_role("button", name=name, exact=True)

    # -- e) chatter -------------------------------------------------------------------------------------------------------
    def chatter(self) -> str:
        rt, s = self.rt, self.slack
        check(self.wait(lambda: rt.undo_info is None, 7), "the undo window never closed")
        check(self.wait(lambda: not self.state()["status"], 8), "the last scene's status line never cleared")
        mid = self.deliver()
        self.settle(2.0)
        check(rt.mode == "silent" and "not a bug report" in rt.reason, f"{mid}: mode {rt.mode}, reason {rt.reason!r}")
        check(not self.state()["visible"], "the card is showing for chatter")
        s.keyboard.press("?")
        self.settle(0.3)
        st = self.state()
        check(st["why"] and "not a bug report" in st["whyText"], f"'?' panel says {st['whyText']!r}")
        self.shot("e-why")
        s.keyboard.press("Escape")
        return f"{mid} stays silent; '?' says: {st['whyText']!r}"

    # -- f) seeded: five runs, split counts, cancel, then two dismissals -------------------------------------------------------
    def seeded(self) -> str:
        rt, s = self.rt, self.slack
        n_issues = len(self.issues())
        self.notice("5 past runs")
        s.keyboard.press("Tab")
        check(self.wait(lambda: rt.mode == "ask", 5), f"Tab did not open a question (mode {rt.mode})")
        st = self.state()
        check(st["chip"] == "Add label 'regression'? 1 of your 2 past runs with this wording had it.", f"first question is {st['chip']!r}")
        check(st["options"] == ["firefox, regression", "firefox", "(no labels)"], f"labels options {st['options']}")
        check(st["sub"] == "", f"the labels question repeats its counts: {st['sub']!r}")
        self.shot("f-ask-labels")
        s.keyboard.press(str(st["options"].index("firefox, regression") + 1))
        check(self.wait(lambda: rt.mode == "ask" and "split 2–1" in self.state()["chip"], 5), f"no priority question (mode {rt.mode})")
        st = self.state()
        check("split 2–1" in st["chip"] and "P1 ×1" in st["sub"] and "P2 ×2" in st["sub"], f"no split counts: {st['chip']!r} / {st['sub']!r}")
        s.keyboard.press("1")
        check(self.wait(lambda: rt.mode == "preview", 5), f"no preview (mode {rt.mode})")
        rows = dict(self.state()["fields"])
        check("firefox" in rows["Labels"] and "regression" in rows["Labels"], f"labels in preview: {rows['Labels']!r}")
        self.shot("f-preview")
        s.keyboard.press("Escape")
        check(self.wait(lambda: rt.mode == "silent", 5), "Esc did not cancel the preview")
        check(len(self.issues()) == n_issues and not rt.results, "something was filed although the person cancelled")
        # the second dismissal: after one Esc Lychee waits for the next move, offers once more, and then stays out of it
        s.locator("#thread-root").click()
        check(self.wait(lambda: rt.mode == "offer", 10), f"no second offer after the person moved on (last: {rt.reason})")
        s.keyboard.press("Escape")
        s.locator("#thread-root").click()
        self.settle(4.0)
        check(rt.mode == "silent" and "dismissed 2" in rt.reason, f"still talking after two dismissals: {rt.mode}: {rt.reason}")
        return (f"'{st['chip']}' with counts {st['sub']!r}; preview labels {rows['Labels']!r}; Esc cancelled (nothing filed); "
                f"2 dismissals -> {rt.reason!r}")


def smoke(out: Path = OUT, status_file: Path | None = None) -> int:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    runs = out / "smoke-runs"
    shutil.rmtree(runs, ignore_errors=True)
    status_file = status_file or out / "smoke-status.json"
    results: list[bool] = []

    def emit(ok: bool, name: str, detail: str) -> None:
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)

    with sync_playwright() as pw:
        browser = launch(pw, headless=True)
        try:
            # pass 1: fresh (no seed runs): everything Lychee knows comes from the one demonstration
            rt = open_desks(browser, [], out_dir=out, runs_dir=runs, status_file=status_file, log=lambda _t: None)
            story = Story(rt, out, "", emit)
            try:
                story.step("a) person files M-2 by hand -> Lychee learns one recipe (rollout validates)", story.demonstrate)
                mid = {}

                def b():
                    d = story.notice("1 past run")
                    mid["id"] = rt.focus
                    return d

                story.step("b) next bug arrives: silent while typing, offer at the pause, 'Matched to 1 past run'", b)
                story.step("c) Tab -> ask priority -> 2 -> preview -> Tab -> filed via the UI, reply in thread",
                           lambda: story.file(mid["id"], "2", "P2", ("regression",)))
                story.step("d) u within 5 s -> reply and ticket removed", lambda: story.undo(mid["id"]))

                def redo():
                    check(story.wait(lambda: rt.mode == "offer", 12), f"no new offer after the undo (last: {rt.reason})")
                    return story.file(mid["id"], "1", "P1", ("regression",))

                story.step("d2) offer again -> accept again (P1) -> final state is filed", redo)
                story.step("d3) Esc on the reply card skips the reply; the ticket stays; the Undo button deletes it", story.skip_reply)
                story.step("d4) an offer never takes the caret: typing in Reply works, card buttons work with the caret in the box", story.caret_safe)
                story.step("e) chatter message stays silent, '?' says why", story.chatter)
                emit(not rt.errors, "no runtime errors", f"{rt.errors}" if rt.errors else "none")
            except Exception:
                pass
            finally:
                _final_status(rt, status_file, emit)
                rt.close()
                rt.pages[0].context.close()
            if all(results):
                # pass 2: seeds + the run just learned
                recipes = load_recipes(False, runs, SEEDS)
                rt = open_desks(browser, recipes, out_dir=out, runs_dir=runs / "pass2", status_file=status_file, log=lambda _t: None)
                story = Story(rt, out, "seeded-", emit)
                try:
                    emit(len(recipes) == 5, "f0) seeds + live run loaded", f"{len(recipes)} recipes: {[r.recipe_id for r in recipes]}")
                    story.step("f) with seeds + the live run: 'Matched to 5 past runs', split counts, Esc cancels, 2 dismissals -> silent", story.seeded)
                    emit(not rt.errors, "no runtime errors", f"{rt.errors}" if rt.errors else "none")
                except Exception:
                    pass
                finally:
                    rt.close()
                    rt.pages[0].context.close()
        finally:
            close_browser(browser)
    ok = bool(results) and all(results)
    print(f"smoke: {sum(results)}/{len(results)} steps passed; screenshots in {out}")
    return 0 if ok else 1


def _final_status(rt: LycheeRuntime, status_file: Path, emit) -> None:
    try:
        data = json.loads(status_file.read_text(encoding="utf-8"))
        ok = data.get("running") is True and data.get("mode") in ("silent", "hint", "offer", "ask") and "reason" in data
        emit(ok, "status file", f"{data}")
    except Exception as e:
        emit(False, "status file", f"{type(e).__name__}: {e}")
