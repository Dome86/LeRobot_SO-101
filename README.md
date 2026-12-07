# SO-ARM101 – POC Maschinenbeschickung

A stand-alone robot cell built from two SO-ARM101 arms, two cameras and a
learned policy. An operator picks a task on an iPad ("put the part in the
box"), and the follower arm carries it out on its own.

This is a private learning project. The goal is to work through everything an
automated machine-tending cell needs, on cheap hardware, before doing it on
industrial equipment: teleoperation, data collection, training, deployment,
an operator interface, and an honest measurement of how reliable the result is.

## Status

As of 7 December 2026:

| Area | State |
|---|---|
| Follower and leader arm | Printed, assembled, motor IDs set, calibrated |
| Teleoperation | Works, including both cameras and live view |
| Operator app | Runs in demo mode with a simulated arm |
| Dataset | Not recorded yet |
| Policy | Not trained yet |
| App driving the real arm | Not implemented yet |
| Autostart on the cell computer | Not set up yet |

Nothing in this repository has moved a real part autonomously so far.

## Hardware

| Part | What I use |
|---|---|
| Arms | SO-ARM101, 3D-printed from [TheRobotStudio/SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100) |
| Electronics | Waveshare SO-ARM101 No-3DP Parts Kit (SE) |
| Follower servos | 6 × ST3215, 12 V |
| Leader servos | 6 × ST3215 Servo (SE): encoder only, no drive |
| Servo boards | 2 × Waveshare Bus Servo Adapter (A) |
| Table camera (`front`) | Logitech C920 HD Pro, 78° field of view, run at 640 × 480, 30 fps |
| Gripper camera (`wrist`) | USB (UVC) camera module, run at 640 × 480, 30 fps |
| Cell computer | Mac mini (M4, 16 GB) |
| Development | MacBook Pro (M4, 32 GB) |
| Operator panel | iPad, in the browser |

Notes from the build:

- Set the motor IDs before assembly. The cables are hard to reach afterwards.
- Keep the SE servos (leader) and the normal servos (follower) apart and
  label each one right after its ID is set.
- The SE leader has no gears holding it. It drops as soon as you let go, and
  the follower follows. Hold the leader for as long as teleoperation runs.
- Put the cameras and the servo boards on separate USB hubs. Sharing one hub
  made the leader board fail to open.
- Switch off autofocus, auto exposure and auto white balance on the table
  camera (Logi Options+ or Logi Tune) and mount it rigidly. A camera that
  refocuses or changes brightness while the arm moves makes every recording
  look different.

## Software

- macOS on Apple Silicon
- Python 3.12 in a native (arm64) Miniforge environment
- [LeRobot](https://github.com/huggingface/lerobot) 0.7.0
- Operator app: FastAPI backend, single-file HTML/JS frontend

### Setup

```bash
git clone https://github.com/Dome86/LeRobot_SO-101
cd LeRobot_SO-101

# Miniforge (arm64), then:
conda create -y -n lerobot python=3.12
source ~/miniforge3/bin/activate lerobot
pip install 'lerobot[core_scripts,feetech]'
```

Check that PyTorch sees the Apple GPU:

```bash
python -c "import lerobot, torch; print(lerobot.__version__, torch.__version__, torch.backends.mps.is_available())"
```

## Bringing up the arms

Replace the ports with the ones `lerobot-find-port` reports.

```bash
# 1. Find the port of each servo board
lerobot-find-port

# 2. Set motor IDs, one servo connected at a time (gripper = 6 ... shoulder pan = 1)
lerobot-setup-motors --robot.type=so101_follower --robot.port=<FOLLOWER_PORT>
lerobot-setup-motors --teleop.type=so101_leader  --teleop.port=<LEADER_PORT>

# 3. Calibrate: joints to mid-range, ENTER, then move every joint through its full range
lerobot-calibrate --robot.type=so101_follower --robot.port=<FOLLOWER_PORT> --robot.id=follower
lerobot-calibrate --teleop.type=so101_leader  --teleop.port=<LEADER_PORT>  --teleop.id=leader

# 4. Teleoperate
lerobot-teleoperate \
    --robot.type=so101_follower --robot.port=<FOLLOWER_PORT> --robot.id=follower \
    --teleop.type=so101_leader  --teleop.port=<LEADER_PORT>  --teleop.id=leader
```

During calibration, watch the live table and only press ENTER once every
listed joint shows a wide gap between MIN and MAX. A joint that was not moved
gets a range of a few steps and will barely move in teleoperation.

### Cameras

```bash
lerobot-find-cameras opencv      # saves test images to outputs/captured_images
```

Teleoperation with both cameras and the live viewer:

```bash
lerobot-teleoperate \
    --robot.type=so101_follower --robot.port=<FOLLOWER_PORT> --robot.id=follower \
    --robot.cameras="{ wrist: {type: opencv, index_or_path: 0, width: 640, height: 480, fps: 30}, front: {type: opencv, index_or_path: 1, width: 640, height: 480, fps: 30}}" \
    --teleop.type=so101_leader --teleop.port=<LEADER_PORT> --teleop.id=leader \
    --display_data=true
```

The camera names `wrist` and `front` are part of every dataset and policy.
Do not rename them later. The index numbers can change when other cameras
(built-in camera, a nearby iPhone) appear or disappear.

## Known issue: a servo runs into its end stop

After calibration, the follower's shoulder servo drove hard into its rear stop
and went into overload protection (red blinking LED) as soon as teleoperation
started. The calibration files and all register values were fine.

Cause: the STS3215 keeps a hidden turn counter. If a joint crosses the encoder
zero point during calibration, the counter is off by one turn (4096 steps)
while the normal position reading still looks correct. The position controller
then drives away from the goal. This is tracked upstream as
[huggingface/lerobot#5324](https://github.com/huggingface/lerobot/issues/5324).

Workaround used here: with torque off, switch the servos to velocity mode and
back to position mode. That clears the counter.

- `scripts/so101_reset.py` checks all six follower servos for the hidden turn
  and clears it.
- `scripts/so101_teleop.sh` runs the reset and then starts teleoperation.
  With `cam` as argument it also starts both cameras and the live viewer.

Run the reset after every new calibration of the follower, and whenever a
servo runs away from its goal.

Both scripts contain the ports of my servo boards as defaults. Set
`SO101_FOLLOWER_PORT` and `SO101_LEADER_PORT` to use your own, and
`SO101_WRIST_CAM` / `SO101_FRONT_CAM` for the camera numbers.

## Recording, training, running

Planned, not done yet. The intended path:

1. **Record** 30 to 50 demonstrations per task with `lerobot-record`, at
   15 fps, both cameras.
2. **Train** an ACT policy, on the Mac (`--policy.device=mps`) or in the cloud.
3. **Measure** the policy over 100 runs and compare the automatic success
   check against manual ratings.
4. **Run** it from the operator app.

Commands and results will be added here once each step has actually worked.

## Operator app

A small web app that turns the cell into something an operator can use
without a terminal. It is served by the cell computer and opened on the iPad.

- Pick a task, start a single run or continuous **automatic** mode
- Live view of the cell (simulated for now, camera feed later)
- Stop button, always visible
- Rating of each run, run log, and an evaluation page with success rate over time
- CSV export of all runs

```bash
cd app
pip install -r requirements.txt
./start.sh                 # then open http://<computer-ip>:8000 on the iPad
```

`ROBOT_MODE=demo` (default) simulates the arm. `ROBOT_MODE=lerobot` is the
placeholder for the real arm and is not implemented yet. Tasks are defined in
`app/tasks.json`. The interface itself is in German; details are in
[`app/README.md`](app/README.md).

## Repository layout

```text
app/                 operator app (FastAPI backend, static frontend, tasks.json)
scripts/             helper scripts (turn-counter reset, teleoperation start)
README.md
```

## Roadmap

- [x] Print and assemble both arms
- [x] Motor IDs, calibration, teleoperation
- [x] Two cameras with live view
- [x] Operator app in demo mode (single run, automatic mode, evaluation)
- [ ] First test recording
- [ ] First dataset (30 to 50 demonstrations)
- [ ] First trained ACT policy
- [ ] Success rate measured over 100 runs
- [ ] App controls the real arm, live camera feed in the app
- [ ] Automatic success check and part-present detection
- [ ] Move to the Mac mini, autostart after power-on

## Ideas beyond the roadmap

Things that could be tried once the basic loop works. None of this is started,
and not all of it will be done.

### Making the cell more reliable

- **Camera-based success check.** A small classifier or plain image
  processing on the `front` camera that decides "part is in the box" after
  every run, so automatic mode no longer needs a human rating.
- **Part-present detection.** Only start a run when a part is actually lying
  in the pick area, and stop cleanly when the supply is empty.
- **Grasp detection from the servo.** Read load or current of the gripper
  servo to tell a closed-on-part grip from a closed-on-nothing grip, without
  an extra sensor.
- **Retry and defined stop.** Try again after a miss, stop with a clear
  message after a set number of misses in a row.
- **Learning from failures.** When the policy fails, take over with the
  leader arm, record the correction, and retrain on these cases.
- **Varied training data.** Record deliberately with different part
  positions, part orientations and lighting, and measure what each adds.

### Comparing approaches

- **Other policy types.** Train Diffusion Policy and SmolVLA on the same
  dataset and compare them with ACT on success rate and cycle time.
- **Classic baseline.** A hand-programmed pick and place with fixed positions
  or simple vision, as a reference for what a learned policy has to beat.
- **Hybrid.** Let the policy do the grasp, and do transport, placing and
  checking with fixed, verifiable motions.
- **Reinforcement learning on the real arm.** Start from the demonstrations
  and improve with human interventions (HIL-SERL in LeRobot).
- **How much data is enough.** Train on 10, 25 and 50 demonstrations and plot
  success rate against dataset size.

### More capable tasks

- **Several tasks in one policy,** selected in the app by a task instruction.
- **Recurring flat parts** instead of a ball, for example stamped sheet-metal
  parts, including placing them onto a pallet in a pattern.
- **Sorting** good and bad parts into two boxes.
- **Two follower arms** for handing over or holding and placing.
- **Depth or a third camera** if two views turn out to be too little.

### Tooling and infrastructure

- **Simulation.** A MuJoCo model of the cell to test policies and app logic
  without wearing out servos, and to try sim-to-real transfer.
- **Cloud training** on Hugging Face Jobs, with the Mac only recording and
  running the policy.
- **Policy on a second machine.** Run inference on a stronger computer and
  keep the cell computer small.
- **Run video archive.** Save a short clip of every run next to its result,
  to look at failures afterwards.
- **Dataset and policy on the Hugging Face Hub,** so results can be
  reproduced and shared.

### Operator app

- Live camera feed with a switch between `front` and `wrist`
- Cycle time, parts per hour and time since the last failure as key figures
- Task editor in the app instead of editing `tasks.json`
- Access protection and a separate maintenance view
- Recording new demonstrations directly from the app

### Safety and the step to industrial hardware

- Hardware stop switch in the follower's power supply
- Detecting a hand in the working area with the table camera and pausing
- Writing down what transfers to an industrial arm and what does not:
  data collection, checks, operator concept, and the reliability figures
  that would be needed there

## Safety

- The stop button in the app is a software stop, not an emergency stop. A
  hardware switch in the follower's power supply is required before the cell
  runs unattended.
- Clamp the follower to the table and keep its working area clear.
- A learned policy is statistical. It will sometimes miss. Reliability comes
  from checking each run, retrying, and stopping in a defined way when checks
  fail, not from the policy alone.

## Credits

- Arm design: [TheRobotStudio SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100)
- Software: [Hugging Face LeRobot](https://github.com/huggingface/lerobot),
  see the [SO-101 guide](https://huggingface.co/docs/lerobot/so101)
- Kit documentation: [Waveshare SO-ARM100/101 wiki](https://www.waveshare.com/wiki/SO-ARM100/101)

## License

Apache-2.0, see [`LICENSE`](LICENSE). The arm design and LeRobot keep their
own licenses.
