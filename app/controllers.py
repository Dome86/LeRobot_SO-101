"""Ansteuerung des Roboterarms.

Der Steuerdienst (app.py) spricht nur mit der Schnittstelle `BaseController`.
Heute gibt es den `DemoController` (simulierter Arm). Sobald der echte Arm
läuft und ein Modell trainiert ist, wird `LeRobotController` ausgefüllt –
an app.py und an der Oberfläche ändert sich dadurch nichts.
"""
from __future__ import annotations

import random
import threading
import time

# Ablaufschritte: (Beginn als Anteil des Laufs, Name).
# Die Oberfläche nutzt dieselbe Einteilung für die Anzeige.
PHASES = [
    (0.00, "Anfahren"),
    (0.25, "Greifen"),
    (0.40, "Transport"),
    (0.75, "Ablegen"),
    (0.90, "Rückfahrt"),
]


def phase_for(progress: float) -> str:
    name = PHASES[0][1]
    for start, label in PHASES:
        if progress >= start:
            name = label
    return name


class BaseController:
    """Gemeinsame Schnittstelle für alle Arten, den Arm zu steuern."""

    mode = "base"
    label = ""
    cameras: list[str] = []
    # Automatik ist nur erlaubt, wenn check() ein echtes Urteil liefert.
    auto_check_available = False

    def start(self, task: dict) -> None:
        """Startet eine Aufgabe und kehrt sofort zurück (Lauf im Hintergrund)."""
        raise NotImplementedError

    def stop(self) -> None:
        """Hält den laufenden Lauf an. Muss jederzeit gefahrlos aufrufbar sein."""
        raise NotImplementedError

    def status(self) -> dict:
        """Liefert running, finished, progress (0..1), phase, hint, error, duration_s."""
        raise NotImplementedError

    def frame(self, camera: str) -> bytes | None:
        """Aktuelles Kamerabild als JPEG oder None, wenn es keines gibt."""
        return None

    def check(self) -> bool:
        """Automatische Prüfung nach einem Lauf: Liegt das Teil am Ablageort?

        Wird nur im Automatikbetrieb aufgerufen und ersetzt dort die Frage
        an den Bediener.
        """
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


class DemoController(BaseController):
    """Simulierter Arm: läuft eine feste Zeit und greift gelegentlich daneben."""

    mode = "demo"
    label = "Demo-Modus mit simuliertem Arm"
    cameras: list[str] = []
    auto_check_available = True  # simulierte Prüfung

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
                raise RuntimeError("Es läuft bereits eine Aufgabe.")
            demo = task.get("demo", {})
            duration = float(demo.get("duration_s", 8))
            success = random.random() < float(demo.get("success_rate", 0.85))
            self._stop.clear()
            self._state = self._idle_state()
            self._state.update(
                running=True,
                duration_s=duration,
                hint="erfolg" if success else "fehlgriff",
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
        # Im Demo-Modus kennt die Simulation das Ergebnis des letzten Laufs.
        with self._lock:
            return self._state["hint"] == "erfolg"


class LeRobotController(BaseController):
    """Platzhalter für den echten Arm – wird in Schritt 2 und 3 ausgefüllt.

    Geplanter Inhalt:
      * __init__: Follower-Arm und Kameras über LeRobot verbinden
        (Ports und Kamera-Indizes aus einer Konfigurationsdatei).
      * start(task): Modell aus task["policy_path"] laden und in einem
        Hintergrund-Thread die Regelschleife laufen lassen
        (Bild + Gelenkstellung lesen -> Modell -> Sollstellung senden),
        mit festem Takt, der zur Aufnahme passt (15 Bilder pro Sekunde).
      * stop(): Schleife beenden und den Arm in eine sichere Haltung bringen.
      * status(): Fortschritt aus der abgelaufenen Zeit, Fehler aus der Schleife.
      * frame(camera): letztes Kamerabild als JPEG für die Live-Ansicht.
      * check(): automatische Prüfung für den Automatikbetrieb, z. B. über
        die Kamera am Ablageort oder die Rückmeldung des Greifers. Erst wenn
        diese Prüfung gegen Handbewertungen bestätigt ist, wird
        auto_check_available auf True gesetzt.
    """

    mode = "lerobot"
    label = "Echter Arm über LeRobot"

    def __init__(self) -> None:
        raise RuntimeError(
            "Der echte Arm ist noch nicht angebunden. "
            "Bitte den Steuerdienst mit ROBOT_MODE=demo starten."
        )


def make_controller(mode: str) -> BaseController:
    if mode == "demo":
        return DemoController()
    if mode == "lerobot":
        return LeRobotController()
    raise RuntimeError(f"Unbekannter ROBOT_MODE: {mode!r} (erlaubt: demo, lerobot)")
