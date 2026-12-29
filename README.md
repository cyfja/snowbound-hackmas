# Snowbound: Santa's Deadline Disaster

Snowbound is a personal study rescue agent designed for Fly.io Sprites. It compares consecutive study-task snapshots, detects deadline changes, calculates an explicit capacity shortfall, and renders a deliberately ugly Christmas sweater. Each missing patch represents 15 minutes of work which cannot fit. It proposes a recovery scenario without applying it or modifying the source tracker.

All example records are synthetic. The deterministic planner uses a fixed scenario date (2026-12-28) and a 120/60/45/45-minute daily budget. The before and after fixtures are included. The offline demo has been tested on Windows and on an actual Fly Sprite; a real read-only connector has not yet been verified. This candidate does not claim verified live connector operation or make model calls.

## Reproduce the offline demo

Python 3.10+, no extra dependencies:

```sh
python -B demo_run.py
python -B -m unittest discover -s tests -v
python -B festive.py --before demo-output/before.report.json --after demo-output/after.report.json --out demo-output/festive.html
```

Open `demo-output/festive.html`. Before: 195 minutes fit. After: 45 minutes cannot fit. The suggested extra 45 minutes is a preview only. Missing work estimates are reported separately, not treated as zero. Exactness assumes divisible tasks, day-level deadlines, and known durations.

## Integration and safety

The intended live connection is the Fly Sprites custom API connector to a dedicated synthetic GitHub study tracker with Issues read-only permission. Agent requests go through the internal Sprite gateway. Keep all tokens out of this repository and the Sprite; verify the connector before presenting a live demo. Never serve state, logs, credentials, Git history, or private files from a public web service. The public preview should serve only explicitly approved synthetic HTML assets from an isolated directory. No public endpoint should trigger a connector call or change a task.

Official event: https://fly.io/hackmas/
