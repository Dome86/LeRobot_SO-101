#!/bin/bash
# Starts the control service. Mode: ROBOT_MODE=demo (default) or lerobot.
cd "$(dirname "$0")"
exec python -m uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
