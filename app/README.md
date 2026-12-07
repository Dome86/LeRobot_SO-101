# POC Maschinenbeschickung – operator app (demo mode)

Operator interface for the SO-ARM101, used from an iPad. At this stage it
drives a **simulated arm**. The real arm and the trained policy will be
connected later in `controllers.py`; the interface stays the same.

## Start

Once, in the LeRobot environment:

```bash
source ~/miniforge3/bin/activate lerobot
cd app
pip install -r requirements.txt
```

Every time:

```bash
source ~/miniforge3/bin/activate lerobot
cd app
./start.sh
```

On first start macOS asks whether incoming network connections are allowed.
Confirm with "Allow", otherwise the iPad cannot reach the app.

## Open

- **On the Mac:** <http://localhost:8000>
- **On the iPad** (same Wi-Fi): `http://NAME.local:8000` or
  `http://IP-ADDRESS:8000`. Name: `scutil --get LocalHostName`,
  address: `ipconfig getifaddr en0`.
- **As an app on the iPad:** in Safari, "Share" → "Add to Home Screen".

## Update to a new version

```bash
git pull
```

Then restart the control service (`Ctrl + C`, then `./start.sh`). The run
log in `data/` and a local logo are not part of the repository and are kept.

## Your own logo

A logo appears in the top right corner if `static/` contains a file named
`logo.svg`, `logo.webp`, `logo.png` or `logo.jpg`. Without a file the spot
stays empty. Logo files are never committed.

## Sections

### Operate

1. Tap a task and choose the run mode.
2. **Single run:** the arm carries out the task once. The app then asks
   whether the part was placed. The answer goes into the run log.
3. **Automatic:** the arm places part after part. After every run an
   automatic check decides between placed and missed. Automatic mode ends
   with "Stop", or halts after 3 misses in a row with a fault that has to be
   acknowledged.
4. "Stop" aborts at any time. Aborted runs do not count towards the success
   rate.

### Evaluation

Key figures, rolling success rate, distribution of outcomes and the most
recent runs, for all tasks or a single one. Single runs can be read off the
chart with a finger or the arrow keys. "Download log" delivers all runs as
CSV.

## What is simulated in demo mode

- The arm and its grasp success (it misses on purpose now and then).
- The automatic check of automatic mode: it knows the outcome of the
  simulation. On the real arm this check has to be built and confirmed
  against manual ratings before automatic mode is enabled.
- The wait for the next part (fixed at 1.5 seconds).

## Files

| File | Purpose |
|---|---|
| `app.py` | Control service: states, single run, automatic mode, run log |
| `controllers.py` | Control of the arm: `DemoController` (done), `LeRobotController` (placeholder) |
| `tasks.json` | Task list. A new entry is a new tile |
| `static/index.html` | Interface |
| `static/logo.*` | Optional logo, local only |
| `data/runs.jsonl` | Log of all runs (created with the first run) |

## Add a task

Add an entry to `tasks.json` and restart the control service:

```json
{
  "id": "unique-name",
  "name": "Text on the tile",
  "object": { "shape": "plate", "color": "#AEB8C4" },
  "target": "box",
  "policy_path": null,
  "demo": { "duration_s": 9, "success_rate": 0.85 }
}
```

`shape` is `ball` or `plate`, `target` is `box` or `pallet`. `policy_path`
stays empty until a trained policy exists for the task. Do not change the
`id` of a task once runs for it are in the log.

The settings of automatic mode are at the top of `app.py`
(`AUTO_PAUSE_S`, `AUTO_MAX_FAILS`).

## About the stop button

The stop in the app is a software stop, not an emergency stop. It depends on
Wi-Fi, browser and control service. The real arm additionally needs a switch
in the power supply of the follower arm that cuts power independently of the
software.

## Not included yet

- Connection of the real arm and the cameras (`LeRobotController`)
- Running a trained policy
- A real automatic check, and detecting that a part is waiting
- Automatic start when the computer is switched on
- Access protection: any device on the same Wi-Fi can operate the app
