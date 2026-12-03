#!/bin/sh
# The Meetings Agent and the phone app API, on $PORT (Jarvis runs as its own service, from its own repository).
cd /app && exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
