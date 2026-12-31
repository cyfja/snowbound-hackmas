# Snowbound: Santa's Deadline Disaster

Snowbound is a read-only study rescue agent on Fly.io Sprites. It compares consecutive study-task snapshots, detects deadline changes, calculates explicit capacity shortfalls, and renders a deliberately ugly Christmas sweater. Each missing patch represents 15 minutes of work that cannot fit. The proposed recovery is a preview: the agent never edits the source tracker or applies a new schedule.

## Live demonstration

- [Fly-hosted live-run report](https://hackmas-demo--snowbound--default--simon-876.sprites.app/)
- [Archived live-run report](https://cyfja.github.io/snowbound-hackmas/live-report.html)
- [Offline fixture demo](https://cyfja.github.io/snowbound-hackmas/)

On 2026-12-31, a real Fly Sprite used its `snowbound-github-readonly` custom API connector to read a dedicated synthetic issue tracker. The initial refresh observed three scheduled tasks and one missing estimate. After separate manual edits to the synthetic tracker, the second refresh detected three changes: a moved deadline, a closed task and a new SQL lab. For the fixed demonstration date 2026-12-28, 165 minutes were due against a 120-minute window: exactly 45 minutes could not fit. The recovery preview adds 45 minutes and leaves zero known deadline shortfall without editing the tracker. Both reports are snapshots of a real connector run using fictional study tasks; they are not records of any student.

The agent is deterministic and makes no LLM/API inference calls. It does not claim to be a model-based scheduler. Exactness assumes divisible tasks, day-level deadlines, and known durations. Incomplete estimates are reported separately.

## Reproduce offline

Python 3.10+, no extra dependencies:

```sh
python -B demo_run.py
python -B -m unittest discover -s tests -v
python -B festive.py --before demo-output/before.report.json --after demo-output/after.report.json --out demo-output/festive.html
```

Open `demo-output/festive.html`.

## Fly Sprites 2 integration

Create a separate synthetic GitHub tracker and a fine-grained, short-lived read-only token scoped to its Issues/Metadata. Configure a custom API connector at `https://api.github.com` and scope Sprite access to the intended Sprite. Keep the credential in Fly's connector configuration only. The gateway URL is returned by Fly's connector lookup; pass that exact internal URL (including `/v1/gateway/custom_api/` for a custom connector) as `--gateway`.

```sh
python -B agent.py --live --repo OWNER/REPO --today 2026-12-28 --budget 120,60,45,45 --state private/state.json --out private/report.html --gateway "$GATEWAY"
```

Never serve private state, logs, credentials, Git history, or project files. The public demo serves one approved synthetic HTML snapshot in an isolated directory; the original Sprite URL stays authenticated. A public request cannot trigger a live connector call or modify a task.

Official event: https://fly.io/hackmas/
