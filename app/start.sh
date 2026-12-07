#!/bin/bash
# Startet den Steuerdienst. Modus: ROBOT_MODE=demo (Standard) oder lerobot.
cd "$(dirname "$0")"
exec python -m uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
