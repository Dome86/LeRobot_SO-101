"""Steuerdienst für die Roboterzelle.

Start:  python -m uvicorn app:app --host 0.0.0.0 --port 8000
Modus:  ROBOT_MODE=demo (Standard) oder ROBOT_MODE=lerobot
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
# Optionales Logo oben rechts: eine dieser Dateien in static/ ablegen (nicht im Repository).
LOGO_FILES = [BASE / "static" / f"logo.{ext}" for ext in ("svg", "webp", "png", "jpg")]

RATED = ("erfolg", "fehlgriff")

# Automatikbetrieb
AUTO_PAUSE_S = 1.5   # Wartezeit, bis das nächste Teil bereitliegt (Demo)
AUTO_MAX_FAILS = 3   # so viele Fehlgriffe in Folge halten die Automatik an


def load_tasks() -> list[dict]:
    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    ids = [t["id"] for t in tasks]
    if len(ids) != len(set(ids)):
        raise RuntimeError("tasks.json enthält doppelte Aufgaben-IDs.")
    return tasks


class Cell:
    """Zustand der Zelle.

    Einzellauf:  bereit -> laeuft -> bewerten -> bereit
    Automatik:   bereit -> laeuft -> wartet -> laeuft -> ... -> bereit
    Fehler führen in beiden Betriebsarten nach stoerung.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.controller = make_controller(os.environ.get("ROBOT_MODE", "demo"))
        self.tasks = load_tasks()
        self.state = "bereit"
        self.run: dict | None = None
        self.auto: dict | None = None
        self.message = ""
        self.runs: list[dict] = []
        DATA_DIR.mkdir(exist_ok=True)
        if RUNS_FILE.exists():
            for line in RUNS_FILE.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.runs.append(json.loads(line))
        # Die Überwachung läuft unabhängig davon, ob eine Oberfläche offen ist.
        self._closing = threading.Event()
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()

    def close(self) -> None:
        self._closing.set()
        self.controller.close()

    # -- Hilfsfunktionen (Aufrufer hält das Lock) -------------------------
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
        self.state = "laeuft"

    def _fault(self, message: str) -> None:
        self.message = message
        self.run = None
        self.auto = None
        self.state = "stoerung"

    def _sync(self) -> None:
        """Gleicht den Zustand mit dem Controller ab und treibt die Automatik."""
        now = time.time()
        if self.state == "laeuft":
            cs = self.controller.status()
            if cs.get("error"):
                self._log("stoerung")
                self._fault(str(cs["error"]))
            elif cs.get("finished"):
                self.run["finished"] = now
                if self.auto is None:
                    self.state = "bewerten"
                else:
                    self._auto_finish(now)
        elif self.state == "wartet":
            auto = self.auto
            if auto is None:
                self.state = "bereit"
            elif now >= auto["next_at"]:
                try:
                    self._begin_run(self.task(auto["task_id"]))
                except Exception as exc:
                    self._fault(f"Automatik: Start fehlgeschlagen: {exc}")

    def _auto_finish(self, now: float) -> None:
        """Wertet einen Automatik-Lauf aus und plant den nächsten."""
        auto = self.auto
        try:
            ok = bool(self.controller.check())
        except Exception as exc:
            self._log("stoerung")
            self._fault(f"Automatische Prüfung fehlgeschlagen: {exc}")
            return
        self._log("erfolg" if ok else "fehlgriff", rated_by="automatisch")
        self.run = None
        auto["count"] += 1
        auto["successes"] += 1 if ok else 0
        auto["fails_in_row"] = 0 if ok else auto["fails_in_row"] + 1
        auto["last_end"] = now
        if auto["fails_in_row"] >= AUTO_MAX_FAILS:
            self._fault(
                f"Automatik angehalten: {AUTO_MAX_FAILS} Fehlgriffe in Folge. "
                f"{auto['successes']} von {auto['count']} Teilen abgelegt."
            )
        else:
            auto["next_at"] = now + AUTO_PAUSE_S
            self.state = "wartet"

    def _watch(self) -> None:
        while not self._closing.wait(0.1):
            with self.lock:
                try:
                    self._sync()
                except Exception as exc:  # die Überwachung darf nie ausfallen
                    self._fault(f"Interner Fehler: {exc}")

    def stats(self, task_id: str) -> dict:
        mine = [r for r in self.runs if r["task_id"] == task_id]
        rated = [r for r in mine if r["outcome"] in RATED]
        wins = sum(1 for r in rated if r["outcome"] == "erfolg")
        return {
            "runs": len(rated),
            "successes": wins,
            "rate": (wins / len(rated)) if rated else None,
            "aborted": sum(1 for r in mine if r["outcome"] == "abgebrochen"),
            "last": [r["outcome"] for r in mine[-20:]],
        }

    # -- Aktionen ----------------------------------------------------------
    def snapshot(self) -> dict:
        with self.lock:
            self._sync()
            cs = self.controller.status()
            run, auto = self.run, self.auto
            active = self.state in ("laeuft", "bewerten") and run is not None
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
            if self.state != "bereit":
                raise HTTPException(409, "Die Zelle ist nicht bereit.")
            task = self.task(task_id)
            if task is None:
                raise HTTPException(404, "Diese Aufgabe gibt es nicht.")
            if auto and not self.controller.auto_check_available:
                raise HTTPException(409, "Für die Automatik fehlt die automatische Prüfung.")
            try:
                self._begin_run(task)
            except Exception as exc:  # Fehler beim Start als Störung zeigen
                self._fault(f"Start fehlgeschlagen: {exc}")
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
        # Das Lock bleibt während des Anhaltens gehalten, damit die
        # Überwachung nicht gleichzeitig den nächsten Lauf startet.
        with self.lock:
            was_auto = self.auto is not None
            self.controller.stop()
            if self.state == "laeuft":
                cs = self.controller.status()
                if cs.get("finished") and not cs.get("error"):
                    # Der Lauf war im selben Moment fertig: regulär abschließen.
                    self.run["finished"] = time.time()
                    if was_auto:
                        self._log(
                            "erfolg" if self.controller.check() else "fehlgriff",
                            rated_by="automatisch",
                        )
                        self.run = None
                        self.state = "bereit"
                    else:
                        self.state = "bewerten"
                else:
                    self._log("abgebrochen")
                    self.run = None
                    self.state = "bereit"
            elif self.state == "wartet":
                self.state = "bereit"
            # Ein beendeter Einzellauf bleibt zur Bewertung stehen.
            self.auto = None

    def rate(self, success: bool) -> None:
        with self.lock:
            self._sync()
            if self.state != "bewerten":
                raise HTTPException(409, "Es gibt gerade keinen Lauf zu bewerten.")
            self._log("erfolg" if success else "fehlgriff", rated_by="manuell")
            self.run = None
            self.state = "bereit"

    def acknowledge(self) -> None:
        with self.lock:
            self.controller.stop()
            if self.state == "stoerung":
                self.run = None
                self.auto = None
                self.message = ""
                self.state = "bereit"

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


app = FastAPI(title="Roboterzelle", lifespan=lifespan)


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
    raise HTTPException(status_code=404, detail="Kein Logo hinterlegt")


@app.get("/api/tasks")
def tasks() -> dict:
    with cell.lock:
        stats = {t["id"]: cell.stats(t["id"]) for t in cell.tasks}
    return {
        "phases": [{"start": s, "name": n} for s, n in PHASES],
        "tasks": [
            {
                "id": t["id"],
                "name": t["name"],
                "object": t.get("object", {}),
                "target": t.get("target", "kiste"),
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
    writer.writerow(["lauf", "aufgabe", "modus", "start", "dauer_s", "ergebnis", "bewertung"])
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
        headers={"Content-Disposition": 'attachment; filename="laeufe.csv"'},
    )


@app.get("/api/camera/{name}")
def camera(name: str) -> StreamingResponse:
    if cell.controller.frame(name) is None:
        raise HTTPException(404, "Diese Kamera liefert kein Bild.")

    def stream():
        while True:
            jpeg = cell.controller.frame(name)
            if jpeg is None:
                break
            yield b"--bild\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
            time.sleep(1 / 15)

    return StreamingResponse(stream(), media_type="multipart/x-mixed-replace; boundary=bild")
