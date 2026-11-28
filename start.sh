#!/bin/sh
# Two processes in one container: Jarvis Memory (internal, port 8010) and the Meetings Agent + phone app API (public, $PORT).
# The Meetings Agent forwards /api/jarvis/* to Jarvis and serves the Jarvis dashboard under /jarvis-ui/.
# Jarvis asks "Groq" for its AI; that address is this app's own endpoint, where an admin chooses Claude, Groq or Gemini.
export JM_LLM_BASE_URL="http://127.0.0.1:${PORT:-8000}/internal/llm/v1"
# Jarvis needs a database. Without one it is not started (saves memory on a small server); the phone app and Meetings still work.
if [ -n "$DATABASE_URL" ] && [ "${START_JARVIS:-1}" != "0" ]; then
  cd /jarvis && /opt/jarvis-venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8010 --no-server-header --workers 1 &
else
  echo "Jarvis Memory is not started (no DATABASE_URL, or START_JARVIS=0)."
fi
cd /app && exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
