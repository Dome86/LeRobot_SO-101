"""Control of the robot arm.

The control service (app.py) only talks to the `BaseController` interface.
Today there is the `DemoController` (simulated arm). Once the real arm runs
and a policy is trained, `LeRobotController` gets filled in. Neither app.py
nor the interface has to change for that.
"""
from __future__ import annotations

import random
import threading
import time

# Phases of a run: (start as a share of the run, name).
# The interface uses the same split for its display.
PHASES = [
    (0.00, "Approach"),
    (0.25, "Grasp"),
    (0.40, "Transport"),
    (0.75, "Place"),
    (0.90, "Return"),
]


def phase_for(progress: float) -> str:
    name = PHASES[0][1]
    for start, label in PHASES:
        if progress >= start:
            name = label
    return name


class BaseController:
    """Common interface for every way of driving the arm."""

    mode = "base"
    label = ""
    cameras: list[str] = []
    # Automatic mode is only allowed if check() returns a real verdict.
    auto_check_available = False

    def start(self, task: dict) -> None:
        """Start a task and return at once (the run continues in the background)."""
        raise NotImplementedError

    def stop(self) -> None:
        """Stop the current run. Must be safe to call at any time."""
        raise NotImplementedError

    def status(self) -> dict:
        """Return running, finished, progress (0..1), phase, hint, error, duration_s."""
        raise NotImplementedError

    def frame(self, camera: str) -> bytes | None:
        """Current camera image as JPEG, or None if there is none."""
        return None

    def check(self) -> bool:
        """Automatic check after a run: is the part at the place position?

        Only called in automatic mode, where it replaces the question to
        the operator.
        """
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


class DemoController(BaseController):
    """Simulated arm: runs for a fixed time and misses now and then."""

    mode = "demo"
    label = "Demo mode with simulated arm"
    cameras: list[str] = []
    auto_check_available = True  # simulated check

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state = self._idle_state()

    @staticmethod
    def _idle_state() -> dict:
        return {
            "running": False,
            "finished": False,
            "progress": 0.0,
            "phase": PHASES[0][1],
            "hint": None,
            "error": None,
            "duration_s": None,
        }

    def start(self, task: dict) -> None:
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("A task is already running.")
            demo = task.get("demo", {})
            duration = float(demo.get("duration_s", 8))
            success = random.random() < float(demo.get("success_rate", 0.85))
            self._stop.clear()
            self._state = self._idle_state()
            self._state.update(
                running=True,
                duration_s=duration,
                hint="success" if success else "miss",
            )
            self._thread = threading.Thread(
                target=self._run, args=(duration,), daemon=True
            )
            self._thread.start()

    def _run(self, duration: float) -> None:
        started = time.monotonic()
        while not self._stop.is_set():
            progress = min(1.0, (time.monotonic() - started) / duration)
            with self._lock:
                self._state["progress"] = progress
                self._state["phase"] = phase_for(progress)
            if progress >= 1.0:
                break
            time.sleep(0.05)
        with self._lock:
            self._state["running"] = False
            self._state["finished"] = not self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    def check(self) -> bool:
        # In demo mode the simulation knows the outcome of the last run.
        with self._lock:
            return self._state["hint"] == "success"


class LeRobotController(BaseController):
    """Placeholder for the real arm, to be filled in later.

    Planned content:
      * __init__: connect the follower arm and the cameras through LeRobot
        (ports and camera numbers from a configuration file).
      * start(task): load the policy from task["policy_path"] and run the
        control loop in a background thread
        (read images + joint positions -> policy -> send target positions),
        at a fixed rate that matches the recordings (15 frames per second).
      * stop(): end the loop and move the arm into a safe pose.
      * status(): progress from the elapsed time, errors from the loop.
      * frame(camera): latest camera image as JPEG for the live view.
      * check(): automatic check for automatic mode, for example with the
        camera at the place position or the feedback of the gripper. Only
        once this check is confirmed against manual ratings is
        auto_check_available set to True.
    """

    mode = "lerobot"
    label = "Real arm through LeRobot"

    def __init__(self) -> None:
        raise RuntimeError(
            "The real arm is not connected yet. "
            "Please start the control service with ROBOT_MODE=demo."
        )


def make_controller(mode: str) -> BaseController:
    if mode == "demo":
        return DemoController()
    if mode == "lerobot":
        return LeRobotController()
    raise RuntimeError(f"Unknown ROBOT_MODE: {mode!r} (allowed: demo, lerobot)")
