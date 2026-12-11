# Preflight: the checklist before day 1

The point of this page is to stop you repeating your own lessons. Our second event of the season repeated at least five
rules the first one had already taught us, because nobody re-read them before starting.

**How to use it:**
- Copy [`templates/PREFLIGHT.md`](../templates/PREFLIGHT.md) into your repo. Before the event, mark every item
  `done`, `n/a: <reason>` or `open`.
- Someone other than the person who filled it in checks it against the repo.
- You're not ready while anything is `open`.
- Run §1 and §5 again at every new round or phase.

`[F#]` points to the field note behind each item in [`lessons/field-notes.md`](../lessons/field-notes.md).

## 1. Rules and scoring
- [ ] Copy the scoring rule from the organisers' own text into the repo, quoted exactly. Note how the **final**
      ranking is made: which split, which file counts, score vs jury weights. [F7, F17]
- [ ] Copy the rules on prior work, open-source code, AI tools, team size and eligibility, quoted. [F16]
- [ ] Write down the deadlines in UTC, with the organisers' time zone next to them.
- [ ] List which outside work you may use (public, licensed, permitted) and how you'll credit it. [F12]

## 2. Repos and secrets
- [ ] Create every event repo **private**, and verify it (`gh api repos/<owner>/<repo> -q .visibility`) before telling
      anyone it's private. [F15]
- [ ] Repos the rules require to be public (submission repos): decide what goes in them and what stays in a private one.
- [ ] Keys live only in `.env` files that are git-ignored, or in a secret store. Write down where each key lives.

## 3. Build and deploy (anything that runs live)
- [ ] Copy your **pre-built deploy kit** into the event repo in hour 1: Dockerfile, CI that builds an image per
      commit, one-command deploy and rollback, a health check, secrets via environment variables. [F13]
- [ ] **Test off the live machine** (CI or a second machine). The live machine only swaps in tested images. [F14]
- [ ] Write a linear runbook: one command per step, with its expected output, tested from a clean machine. Never chain
      "check" and "submit" in one command. [F9]
- [ ] Before the first round, do a full-size timing run of your entry on the real hardware, and keep a fast fallback. [F8]

## 4. People and decisions
- [ ] Name a captain, a **deputy who can decide alone at night**, whoever operates each machine, and who submits. [F10, F18]
- [ ] Write a decision list: what needs the captain, and what the deputy or a lead may decide alone.
- [ ] If you use AI agents, budget their usage limits for the night and plan how they restart after a limit
      reset. [F11]

## 5. Evidence and changes
- [ ] Build the official-scale scorer or replay **before** ranking ideas. Check the first official number against it. [F2, F6]
- [ ] After every round, read the 2–3 costliest cases before touching settings. [F5, F19]
- [ ] Size the check to the change: narrow fixes get a short replay plus a quick second read; big changes get the full gate. [F20]
- [ ] Late changes ship only after their independent check. Before reverting, run a 30-second old-vs-new check on
      the failing input. Freeze 60 minutes before the end. [F21, F22]
- [ ] Set your risk appetite from the ranking maths: bet when a bad round can't cost a place, de-risk when you're ahead. [F23]
- [ ] Ideas that have only won in your own simulator stay off until they win on real results. [F4]

## 6. Pitch (judged events)
- [ ] Use a pitch template with a **production slide**: architecture, CI/CD, monitoring, rollback, how it scales. [F13]
- [ ] Rehearse twice with Q&A. Name the pitch owner at least 6 h before judging.

## 7. After
- [ ] Write a lessons file within 48 h ([`debrief.md`](debrief.md)), noting any earlier rule you broke again.
- [ ] Clean up: delete merged branches, and set each repo private, public or archived as decided.
