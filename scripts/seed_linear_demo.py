"""Seed fictional episodes: a Slack DM from <sender> about a Leash bug, then filed in Linear's <workspace> workspace.

    uv run python scripts/seed_linear_demo.py --home ~/.marble/personal [--workspace leash] [--sender Shaurya]

Writes the real store format (events.jsonl, appended through EpisodeStore) so `marble` learns the handoff on start.
All data is synthetic. Target names follow Linear's new-issue form as best known (title "Issue title", description
"Add description…", button "Create issue"): UNVERIFIED against the live site. If they differ, file two real issues
before the demo and Marble learns the real names (docs/DEMO_LINEAR.md).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from marble_cognition.personal.capture import EpisodeStore  # noqa: E402
from marble_cognition.personal.contracts import PageEvent, Target  # noqa: E402

ISSUES = [
    ("Gateway returns 502 on streamed responses",
     "Streaming completions through the gateway fail after ~30s with a 502.\nRepro: any chat call with stream=true.",
     "High", "Bug"),
    ("Per-app spend cap not enforced",
     "An app with a $5 cap kept spending past it during the load test.", "Urgent", "Bug"),
    ("Stats page shows wrong model for auto",
     "Requests routed by auto show the default model name instead of the one actually used.", "Medium", "Bug"),
    ("Model override ignored when MARBLE_LLM_MODEL=auto",
     "Setting the override has no effect if the env var is auto; the router picks anyway.", "High", "Bug"),
    ("Dashboard latency chart is empty after restart",
     "The latency chart shows no data until the first new request lands.", "Low", "Improvement"),
]


def message_text(title: str, desc: str, prio: str, label: str) -> str:
    return f"{title}\n{desc}\nPriority: {prio}\nLabel: {label}"


def episodes(sender: str, workspace: str, slack: str, linear: str, slack_path: str, team_path: str,
             start: float, n: int = 5) -> list[PageEvent]:
    out: list[PageEvent] = []
    for i, (title, desc, prio, label) in enumerate(ISSUES[:n]):
        t = start + i * 3600.0
        s_tab, l_tab = f"seed-slack-{i}", f"seed-linear-{i}"
        lurl = f"{linear}/{workspace}" + (f"/{team_path}" if team_path else "")

        def ev(dt, tab, origin, url, kind, **kw):
            default = f"{sender} (DM) - Slack" if origin == slack else "Issues - Linear"
            out.append(PageEvent(ts=t + dt, tab_id=tab, url=url, origin=origin, title=kw.pop("title", default), kind=kind,
                                 **kw))

        ev(0, s_tab, slack, slack + slack_path, "message", title=f"{sender} (DM) - Slack",
           target=Target(role="message", name=sender, tag="div"), value_class="text",
           value=message_text(title, desc, prio, label))
        ev(20, l_tab, linear, lurl, "navigate", title="Issues - Linear")
        ev(22, l_tab, linear, lurl, "click", target=Target(role="button", name="New issue", tag="button"))
        ev(30, l_tab, linear, lurl, "input", value_class="text", value=title,
           target=Target(role="textbox", name="Issue title", tag="div"))
        ev(45, l_tab, linear, lurl, "input", value_class="text", value=desc,
           target=Target(role="textbox", name="Add description…", tag="div"))
        ev(50, l_tab, linear, lurl, "click", target=Target(role="button", name="Priority", tag="button"))
        ev(52, l_tab, linear, lurl, "click", target=Target(role="option", name=prio, tag="div"))
        ev(55, l_tab, linear, lurl, "click", target=Target(role="button", name="Labels", tag="button"))
        ev(57, l_tab, linear, lurl, "click", target=Target(role="option", name=label, tag="div"))
        ev(60, l_tab, linear, lurl, "click", target=Target(role="button", name="Create issue", tag="button"))
    return out


def seed(home: Path, workspace: str = "leash", sender: str = "Shaurya", slack: str = "https://app.slack.com",
         linear: str = "https://linear.app", slack_path: str = "/client/T0DEMO/D0DEMO", team_path: str = "",
         n: int = 5, start: float | None = None) -> int:
    store = EpisodeStore(home)
    start = start if start is not None else time.time() - 7 * 86400
    evs = episodes(sender, workspace, slack, linear, slack_path, team_path, start, n)
    for e in evs:
        store.append(e)
    return len(evs)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--home", type=Path, default=Path.home() / ".marble" / "personal")
    p.add_argument("--workspace", default="leash")
    p.add_argument("--sender", default="Shaurya")
    p.add_argument("--count", type=int, default=5)
    a = p.parse_args(argv)
    n = seed(a.home.expanduser(), a.workspace, a.sender, n=a.count)
    print(f"wrote {n} events ({a.count} episodes) to {a.home.expanduser() / 'events.jsonl'}")
    from marble_cognition.personal.handoff import learn_handoffs
    for h in learn_handoffs(EpisodeStore(a.home.expanduser()).events()):
        print(f"learned: {h.routine().title}  support={h.support}  steps={len(h.steps)}  "
              f"hold={h.commit.target.name if h.commit and h.commit.target else None}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
