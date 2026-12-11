# Hackathons (24–48 h)

Two kinds, often mixed: **judged** (a pitch and a jury, sometimes partly scored) and **auto-scored** (hidden tests,
a leaderboard, no pitch).

## Before the event
- **Read the guidebook and rules fully,** including the subpages. Note:
  - team size;
  - the team-lock time (being "registered together" often isn't a team);
  - the challenge-ranking deadline;
  - the submission cutoff;
  - judging criteria;
  - prior-code and AI rules.
- **Bring a deploy kit,** tested and generic (no challenge logic before the start):
  - a Dockerfile and docker-compose;
  - CI that builds and tests each commit;
  - one-command deploy to a free tier;
  - rollback, a health check, env-based config;
  - a minimal Kubernetes manifest if you want a "how it scales" story.
- **Bring a pitch template** with a production slide (architecture, CI/CD, monitoring, rollback, scaling).
- **Agree roles:** captain (ranks challenges, final calls), builder(s), a deployer, a pitch owner, and a night deputy.
- **Install tools at home;** the venue Wi-Fi is shared by hundreds. Pack an extension lead.
- Book any recruiter or partner 1:1s in advance. They fill up.

## Choosing a challenge
- Go to the presentations of your top two. Ask how it's judged and what "production-ready" means to them.
- **Prefer challenges with an objective score and a local way to check it** (fixtures, a scorer, a data generator).
  You can iterate there; elsewhere you're guessing.
- Skip challenges you can't test locally or whose data you can't handle on your machines (e.g. 100+ GB uploads).

## Hour plan (24 h judged event)
| Hours | Do |
|---|---|
| 0–1 | Repo (private) from the kit; read the brief twice; write the scoring and judging rules into the repo |
| 1–3 | A thin end-to-end version that runs, deployed |
| 3–14 | Improve the core; measure each change against a fixed check |
| 14–18 | Night: deputy decides; agents run only pre-agreed lanes |
| 18–T−3 h | Polish, stability, a demo path that can't fail |
| T−3 h | Freeze features; build the pitch; production slide |
| T−2 h | Rehearse ×2 with Q&A |
| T−1 h | Submit early; verify what was received |

## Auto-scored tracks
- **Correct first, fast second.** A wrong output usually scores zero, so build an exact local checker first.
- **Measure the way the scorer measures:** the same container, command and data size, end to end, best of N.
  Find out what the timer includes (container start-up, input read).
- Local and official machines differ. Calibrate with your first submission, then **don't spend submissions on changes
  smaller than the board's noise**. One speed track's machines varied by ~20%. [F16]
- **Profile, then cut the biggest cost.** Guessing optimisations wastes the night.
- Get a valid entry on the board early, as a safety net, then improve.

## Judged tracks
- Juries reward a credible **path to production**. In one event, a team that was close on the score but behind on
  "production-ready cloud design" (containers, orchestration) finished 2nd instead of 1st. [F13]
- Show it running, not slides about it running.
- Name the pitch owner by T−6 h. Rehearse twice.

## After
Debrief within 48 h ([`debrief.md`](debrief.md)). Ask the judges what separated you from the winner, and write
down their answer.
