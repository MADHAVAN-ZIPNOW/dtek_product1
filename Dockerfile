# One container: React UI (built) + FastAPI backend + Claude Code CLI.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Jarvis dashboard (unchanged code), built to be served under /jarvis-ui/ next to the Meetings UI.
FROM node:22-slim AS jarvis-web
WORKDIR /web
COPY jarvis_memory/web/package.json jarvis_memory/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY jarvis_memory/web/ ./
RUN npx vite build --base=/jarvis-ui/ --outDir /out --emptyOutDir

FROM node:22-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv git ca-certificates ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @anthropic-ai/claude-code \
 && python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
# Jarvis Memory backend (unchanged code) runs as a second process in its own environment; the Meetings app forwards /api/jarvis/* to it.
RUN python3 -m venv /opt/jarvis-venv
COPY jarvis_memory/requirements.txt /jarvis/requirements.txt
RUN /opt/jarvis-venv/bin/pip install --no-cache-dir -r /jarvis/requirements.txt
COPY jarvis_memory/app /jarvis/app
COPY jarvis_memory/migrations /jarvis/migrations
# Azure CLI (Claude runs `az` as the signed-in person) + its Azure DevOps extension, installed once for everyone.
ENV AZURE_EXTENSION_DIR=/opt/azext AZURE_CORE_COLLECT_TELEMETRY=false
RUN pip install azure-cli  && az extension add --name azure-devops --yes
# Free speech-to-text (Whisper): the model is NOT in the image (it is 1.5 GB). The app downloads it once, in the background, right after
# it starts, into the data volume, so it survives restarts and the image builds in minutes.
ENV HF_HOME=/home/app/data/hf
COPY backend/app ./app
COPY --from=web /web/dist /app/static
COPY --from=jarvis-web /out /app/jarvis-ui
COPY start.sh /app/start.sh
COPY downloads /app/downloads
COPY jarvis-android/app/src/main/assets/www /app/phone_www
ENV PHONE_WWW_DIR=/app/phone_www DOWNLOADS_DIR=/app/downloads STATIC_DIR=/app/static JARVIS_UI_DIR=/app/jarvis-ui JARVIS_URL=http://127.0.0.1:8010 JM_SELF_TICK=0 HOME=/home/app
# Where the app keeps its files (sign-ins, meetings). On Render a disk can be mounted at /home/app/data to keep them.
ENV SESSION_DIR=/home/app/data/sessions MEETING_DIR=/home/app/data/meetings
# The app runs as the non-root user "app" (Claude Code keeps its config under $HOME). The container STARTS as root only to hand the data
# folder to that user (a Render disk is mounted owned by root), then drops to "app" for good.
RUN useradd -m app && mkdir -p /home/app/data && chown -R app:app /app /home/app /jarvis && chmod +x /app/start.sh
EXPOSE 8000
CMD ["sh", "-c", "chown -R app:app /home/app/data 2>/dev/null; exec su -m app -s /bin/sh -c \"sh /app/start.sh\""]
