"""Control service for the robot cell.

Start:  python -m uvicorn app:app --host 0.0.0.0 --port 8000
Mode:   ROBOT_MODE=demo (default) or ROBOT_MODE=lerobot
"""
from __future__ import annotations

import csv
import io
import json
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from controllers import PHASES, make_controller

BASE = Path(__file__).resolve().parent
TASKS_FILE = BASE / "tasks.json"
DATA_DIR = BASE / "data"
RUNS_FILE = DATA_DIR / "runs.jsonl"
INDEX_FILE = BASE / "static" / "index.html"
# Optional logo in the top right corner: put one of these files into static/ (not part of the repository).
LOGO_FILES = [BASE / "static" / f"logo.{ext}" for ext in ("svg", "webp", "png", "jpg")]

RATED = ("success", "miss")

# Automatic mode
AUTO_PAUSE_S = 1.5   # wait until the next part is ready (demo)
AUTO_MAX_FAILS = 3   # this many misses in a row halt automatic mode


def load_tasks() -> list[dict]:
    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    ids = [t["id"] for t in tasks]
    if len(ids) != len(set(ids)):
        raise RuntimeError("tasks.json contains duplicate task ids.")
    return tasks


class Cell:
    """State of the cell.

    Single run:  ready -> running -> rating -> ready
    Automatic:   ready -> running -> waiting -> running -> ... -> ready
    Errors lead to fault in both modes.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.controller = make_controller(os.environ.get("ROBOT_MODE", "demo"))
        self.tasks = load_tasks()
        self.state = "ready"
        self.run: dict | None = None
        self.auto: dict | None = None
        self.message = ""
        self.runs: list[dict] = []
        DATA_DIR.mkdir(exist_ok=True)
        if RUNS_FILE.exists():
            for line in RUNS_FILE.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.runs.append(json.loads(line))
        # The watcher runs whether or not an interface is open.
        self._closing = threading.Event()
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()

    def close(self) -> None:
        self._closing.set()
        self.controller.close()

    # -- Helpers (the caller holds the lock) ------------------------------
    def task(self, task_id: str) -> dict | None:
        return next((t for t in self.tasks if t["id"] == task_id), None)

    def _log(self, outcome: str, rated_by: str | None = None) -> None:
        run = self.run
        if run is None:
            return
        ended = run.get("finished") or time.time()
        entry = {
            "id": run["id"],
            "task_id": run["task_id"],
            "mode": self.controller.mode,
            "started_at": datetime.fromtimestamp(run["started"]).isoformat(timespec="seconds"),
            "duration_s": round(ended - run["started"], 1),
            "outcome": outcome,
            "rated_by": rated_by,
        }
        self.runs.append(entry)
        with RUNS_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _begin_run(self, task: dict) -> None:
        self.controller.start(task)
        self.run = {"id": uuid.uuid4().hex[:8], "task_id": task["id"], "started": time.time()}
        self.state = "running"

    def _fault(self, message: str) -> None:
        self.message = message
        self.run = None
        self.auto = None
        self.state = "fault"

    def _sync(self) -> None:
        """Sync the state with the controller and drive automatic mode."""
        now = time.time()
        if self.state == "running":
            cs = self.controller.status()
            if cs.get("error"):
                self._log("fault")
                self._fault(str(cs["error"]))
            elif cs.get("finished"):
                self.run["finished"] = now
                if self.auto is None:
                    self.state = "rating"
                else:
                    self._auto_finish(now)
        elif self.state == "waiting":
            auto = self.auto
            if auto is None:
                self.state = "ready"
            elif now >= auto["next_at"]:
                try:
                    self._begin_run(self.task(auto["task_id"]))
                except Exception as exc:
                    self._fault(f"Automatic mode: start failed: {exc}")

    def _auto_finish(self, now: float) -> None:
        """Evaluate a run of automatic mode and schedule the next one."""
        auto = self.auto
        try:
            ok = bool(self.controller.check())
        except Exception as exc:
            self._log("fault")
            self._fault(f"Automatic check failed: {exc}")
            return
        self._log("success" if ok else "miss", rated_by="automatic")
        self.run = None
        auto["count"] += 1
        auto["successes"] += 1 if ok else 0
        auto["fails_in_row"] = 0 if ok else auto["fails_in_row"] + 1
        auto["last_end"] = now
        if auto["fails_in_row"] >= AUTO_MAX_FAILS:
            self._fault(
                f"Automatic mode halted: {AUTO_MAX_FAILS} misses in a row. "
                f"{auto['successes']} of {auto['count']} parts placed."
            )
        else:
            auto["next_at"] = now + AUTO_PAUSE_S
            self.state = "waiting"

    def _watch(self) -> None:
        while not self._closing.wait(0.1):
            with self.lock:
                try:
                    self._sync()
                except Exception as exc:  # the watcher must never die
                    self._fault(f"Internal error: {exc}")

    def stats(self, task_id: str) -> dict:
        mine = [r for r in self.runs if r["task_id"] == task_id]
        rated = [r for r in mine if r["outcome"] in RATED]
        wins = sum(1 for r in rated if r["outcome"] == "success")
        return {
            "runs": len(rated),
            "successes": wins,
            "rate": (wins / len(rated)) if rated else None,
            "aborted": sum(1 for r in mine if r["outcome"] == "aborted"),
            "last": [r["outcome"] for r in mine[-20:]],
        }

    # -- Actions ----------------------------------------------------------
    def snapshot(self) -> dict:
        with self.lock:
            self._sync()
            cs = self.controller.status()
            run, auto = self.run, self.auto
            active = self.state in ("running", "rating") and run is not None
            task_id = run["task_id"] if active else (auto["task_id"] if auto else None)
            auto_view = None
            if auto is not None:
                cycle = None
                if auto["count"] and auto["last_end"]:
                    cycle = round((auto["last_end"] - auto["started"]) / auto["count"], 1)
                auto_view = {
                    "count": auto["count"],
                    "successes": auto["successes"],
                    "fails_in_row": auto["fails_in_row"],
                    "cycle_s": cycle,
                }
            return {
                "state": self.state,
                "mode": self.controller.mode,
                "mode_label": self.controller.label,
                "cameras": self.controller.cameras,
                "task_id": task_id,
                "progress": cs.get("progress", 0.0) if active else 0.0,
                "phase": cs.get("phase") if active else None,
                "hint": cs.get("hint") if active else None,
                "duration_s": cs.get("duration_s") if active else None,
                "message": self.message,
                "auto": auto_view,
                "auto_available": bool(self.controller.auto_check_available),
                "auto_max_fails": AUTO_MAX_FAILS,
            }

    def start(self, task_id: str, auto: bool = False) -> None:
        with self.lock:
            self._sync()
            if self.state != "ready":
                raise HTTPException(409, "The cell is not ready.")
            task = self.task(task_id)
            if task is None:
                raise HTTPException(404, "This task does not exist.")
            if auto and not self.controller.auto_check_available:
                raise HTTPException(409, "Automatic mode needs the automatic check, which is not available.")
            try:
                self._begin_run(task)
            except Exception as exc:  # show a failed start as a fault
                self._fault(f"Start failed: {exc}")
                raise HTTPException(500, self.message) from exc
            self.message = ""
            if auto:
                self.auto = {
                    "task_id": task_id,
                    "started": self.run["started"],
                    "count": 0,
                    "successes": 0,
                    "fails_in_row": 0,
                    "last_end": None,
                    "next_at": 0.0,
                }

    def stop(self) -> None:
        # The lock stays held while stopping, so the watcher cannot start
        # the next run at the same time.
        with self.lock:
            was_auto = self.auto is not None
            self.controller.stop()
            if self.state == "running":
                cs = self.controller.status()
                if cs.get("finished") and not cs.get("error"):
                    # The run finished at the same moment: close it normally.
                    self.run["finished"] = time.time()
                    if was_auto:
                        self._log(
                            "success" if self.controller.check() else "miss",
                            rated_by="automatic",
                        )
                        self.run = None
                        self.state = "ready"
                    else:
                        self.state = "rating"
                else:
                    self._log("aborted")
                    self.run = None
                    self.state = "ready"
            elif self.state == "waiting":
                self.state = "ready"
            # A finished single run stays open for rating.
            self.auto = None

    def rate(self, success: bool) -> None:
        with self.lock:
            self._sync()
            if self.state != "rating":
                raise HTTPException(409, "There is no run to rate right now.")
            self._log("success" if success else "miss", rated_by="manual")
            self.run = None
            self.state = "ready"

    def acknowledge(self) -> None:
        with self.lock:
            self.controller.stop()
            if self.state == "fault":
                self.run = None
                self.auto = None
                self.message = ""
                self.state = "ready"

    def all_runs(self) -> list[dict]:
        with self.lock:
            return list(self.runs[-1000:])


cell: Cell | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global cell
    cell = Cell()
    yield
    cell.close()


app = FastAPI(title="Robot cell", lifespan=lifespan)


class StartBody(BaseModel):
    task_id: str
    auto: bool = False


class RateBody(BaseModel):
    success: bool


@app.get("/")
def index() -> FileResponse:
    return FileResponse(INDEX_FILE, headers={"Cache-Control": "no-store"})


@app.get("/logo")
def logo() -> FileResponse:
    for path in LOGO_FILES:
        if path.is_file():
            return FileResponse(path)
    raise HTTPException(status_code=404, detail="No logo file present")


@app.get("/api/tasks")
def tasks() -> dict:
    with cell.lock:
        stats = {t["id"]: cell.stats(t["id"]) for t in cell.tasks}
    return {
        "logo": any(path.is_file() for path in LOGO_FILES),
        "phases": [{"start": s, "name": n} for s, n in PHASES],
        "tasks": [
            {
                "id": t["id"],
                "name": t["name"],
                "object": t.get("object", {}),
                "target": t.get("target", "box"),
                "has_policy": bool(t.get("policy_path")),
                "stats": stats[t["id"]],
            }
            for t in cell.tasks
        ],
    }


@app.get("/api/status")
def status() -> dict:
    return cell.snapshot()


@app.post("/api/start")
def start(body: StartBody) -> dict:
    cell.start(body.task_id, auto=body.auto)
    return cell.snapshot()


@app.post("/api/stop")
def stop() -> dict:
    cell.stop()
    return cell.snapshot()


@app.post("/api/rate")
def rate(body: RateBody) -> dict:
    cell.rate(body.success)
    return cell.snapshot()


@app.post("/api/acknowledge")
def acknowledge() -> dict:
    cell.acknowledge()
    return cell.snapshot()


@app.get("/api/runs")
def runs() -> dict:
    return {"runs": cell.all_runs()}


@app.get("/api/runs.csv")
def runs_csv() -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["run", "task", "mode", "start", "duration_s", "outcome", "rated_by"])
    for r in cell.all_runs():
        writer.writerow(
            [
                r["id"], r["task_id"], r["mode"], r["started_at"], r["duration_s"],
                r["outcome"], r.get("rated_by") or "",
            ]
        )
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="runs.csv"'},
    )


@app.get("/api/camera/{name}")
def camera(name: str) -> StreamingResponse:
    if cell.controller.frame(name) is None:
        raise HTTPException(404, "This camera delivers no image.")

    def stream():
        while True:
            jpeg = cell.controller.frame(name)
            if jpeg is None:
                break
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
            time.sleep(1 / 15)

    return StreamingResponse(stream(), media_type="multipart/x-mixed-replace; boundary=frame")
