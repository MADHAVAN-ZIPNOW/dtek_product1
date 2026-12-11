# Meetings Agent: project guide for Claude (read this first)

This file is loaded automatically at the start of every Claude Code session in this folder. It explains what the project is, how it
works, what was decided, and what state it is in, so a new session can continue without asking the owner to repeat anything.

## 1. What this project is

**Meetings Agent** is the *Meetings* feature of **Team Pulse** copied into its own standalone project (created 2026-11-28).
Team Pulse lives at `D:\M A D H A V A N\DTEK\Projects\Automation\Team-Pulse` and **still has the same feature**: the owner chose to
**keep both**. They are now two separate projects. **Never edit Team-Pulse from here** unless the owner asks, and do not assume a
change here is wanted there.

The code was taken from Team-Pulse commit `fe65139` (the last commit before the Claude Monitor dashboard work), so it is the Meetings code that was
already running in production. Everything else was removed: PR Assistant chat, Problem Radar, Google Trends, Claude Monitor,
the sidebar and the Claude account switching. Nothing in this project should depend on those.

## 2. What it does (end to end)

1. The signed-in person opens **Meetings**. They either:
   - pick a finished meeting from their **Teams calendar** (Microsoft Graph), or
   - upload a **recording** (video/audio) or **transcript** (.vtt, or plain "Name: text"), or
   - start a live meeting and type/speak lines (browser microphone), or
   - switch on **automatic mode**: the server checks their Teams calendar every few minutes and processes meetings they organized that
     ended after they turned it on.
2. For a recording: **ffmpeg** extracts the audio, and **Groq** (`whisper-large-v3-turbo`) turns it into text with times. Only the
   audio goes to Groq, never the video. A local Whisper model (`faster-whisper`) and Azure AI Speech exist as alternatives.
3. **Claude** (Claude Agent SDK, using `CLAUDE_CODE_OAUTH_TOKEN`) reads the lines. When someone says "Claude, create a PBI and add
   subtasks...", it creates the work items in **Azure DevOps** as the signed-in person. Every action can be **undone**. It can also
   translate lines (Tamil/English) and answer questions about a meeting.
4. Claude fills the person's own **Excel "Discussion Log"** (OneDrive/SharePoint) through Microsoft Graph: new topics become rows,
   existing topics are updated, and an existing cell value is never blanked.
5. Meetings are saved **encrypted** (Fernet, key derived from `SESSION_SECRET`), one folder per person, and deleted after
   `MEETING_RETENTION_DAYS` (default 90). If `SESSION_SECRET` changes, old meetings can no longer be read.

## 3. Layout

```
Meetings-Agent/
  CLAUDE.md                  this file
  README.md                  short human readme
  .env                       real settings and secrets (git-ignored; never print or commit)
  .env.example               documented template
  Dockerfile  render.yaml    one container: React UI + FastAPI + Claude Code CLI + Azure CLI + ffmpeg
  backend/
    requirements.txt  pyproject.toml
    app/
      main.py                app wiring: sessions, auth, Claude service, meetings, auto-processor, static UI
      config.py              every setting, read from the environment (.env)
      auth/                  microsoft_auth.py (MSAL, Entra app), dependencies.py (session, CSRF origin check, per-user ADO client)
      azure_devops/          client.py (REST), models.py
      claude/claude_code_service.py   runs Claude via the Agent SDK (run_custom / ask)
      routes/                auth_routes, az_routes (az CLI sign-in), azure_routes (orgs + projects only), meeting_routes
      services/
        meeting_agent.py     the agent: lines in, work items out, undo, translate, ask
        meeting_import.py    uploads and Teams imports (transcript or recording)
        meeting_auto.py      automatic processing of finished meetings
        meeting_log.py       fills the Excel Discussion Log
        meeting_store.py     encrypted on-disk storage
        graph_teams.py       Microsoft Graph: calendar, transcripts, recordings
        speech_groq.py  speech_local.py  speech_azure.py   speech-to-text (and ffmpeg helpers)
        transcript_parse.py  session_store.py  rate_limit.py  azure_cli.py  az_policy.py
    tests/                   55 tests for meetings, speech, import, auto
  frontend/
    .env                     BACKEND_URL and FRONTEND_PORT for the dev server
    src/pages/               MeetingsPage.tsx (the whole feature), LoginPage.tsx, MainPage.tsx (header + MeetingsPage)
    src/components/          Header, AzAccount, common
    src/hooks/ src/lib/      useAuth, useAsync, useLiveMic, api.ts (only the calls Meetings needs)
```

API routes (all under `/api/meetings`, signed-in users only): `status`, `auto` (GET/POST), `excel` (GET/POST), `teams/calendar`,
`teams/import`, `import`, list/create, `{id}` get/delete, `{id}/project`, `translate`, `ask`, `end`, `fill-excel`, `lines`,
`actions/{id}/undo`, `stream`, `video`, `export`. Plus `/api/azure/organizations` and `/api/azure/projects`, `/api/az/*`, `/auth/*`,
`/api/health`.

## 4. Access: who is signed in and how (important)

Everything runs **as the signed-in person**; nothing is shared between people.

| Needed for | Comes from |
|---|---|
| Azure DevOps (projects, work items) | the person's Microsoft sign-in token, or their own `az login` |
| Teams calendar, transcript, recording | Microsoft Graph via **Sign in with Microsoft** (Entra app registration "Team Pulse") |
| Excel file | Graph `Files.ReadWrite`, requested separately so a missing approval can never break video |
| Summaries and work-item planning | Claude, `CLAUDE_CODE_OAUTH_TOKEN` |
| Speech-to-text | Groq, `GROQ_API_KEY` |

- **The Azure CLI cannot reach Teams or Excel.** Its Graph token has no Calendars, OnlineMeetings or Files scopes (checked). So Teams video
  and Excel require the Microsoft (MSAL) sign-in. `AUTH_MODE=az_login` signs in with `az login` instead: Azure DevOps and uploaded
  files work, Teams and Excel do not.
- Graph scopes used: `Calendars.Read`, `OnlineMeetings.Read`, `OnlineMeetingTranscript.Read.All`, `OnlineMeetingRecording.Read.All`
  (these need **admin consent**), and `Files.ReadWrite` for Excel. They are asked for later, silently, never at sign-in.
- **Do not change the auth code or the sign-in flow** unless the owner asks. The owner wants the original "Sign in with Microsoft"
  kept (this was the rule in Team-Pulse and carries over). Never commit `AUTH_MODE=azure_cli` or device-code settings.
- The Entra app **"Team Pulse"** (client id in `.env`) is **shared with Team-Pulse**. Its allowed sign-in addresses (redirect URIs) were:
  `http://localhost:8001/auth/callback` and `https://team-pulse-po1t.onrender.com/auth/callback`.
  **`http://localhost:8002/auth/callback` still has to be added** for this project (see section 6). Be careful: `az ad app update
  --web-redirect-uris` **replaces the whole list**, so always include every existing address.

## 5. Ports, running, Docker

- This project: backend **8002**, frontend dev server **5181**. Team-Pulse: backend 8001, frontend 5180. They can run together.
- Docker image `meetings-agent`, container `meetings-agent`, host port **8002** (container 8000), data volume `meetings-agent-data`.
  In Docker the UI and API share one address, **http://localhost:8002** (set `FRONTEND_URL=http://localhost:8002` for the container).
  ```powershell
  docker build -t meetings-agent .
  docker run -d --name meetings-agent --env-file .env -e FRONTEND_URL=http://localhost:8002 `
    -e SESSION_DIR=/home/app/data/sessions -e MEETING_DIR=/home/app/data/meetings `
    -v meetings-agent-data:/home/app/data -p 8002:8000 meetings-agent
  docker stop meetings-agent ; docker start meetings-agent
  ```
  Docker's `--env-file` rejects spaces around `=` (for example `KEY =value`); keep `.env` lines as `KEY=value`.
  Docker Desktop must be running (start it first if `docker info` cannot connect).
- Without Docker (dev): backend `cd backend; .venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8002`;
  frontend `cd frontend; npm run dev` and open http://localhost:5181. The venv and `node_modules` already exist.
- Tests: `cd backend; .venv\Scripts\python -m pytest -q` (55 pass). Frontend check: `cd frontend; npx tsc -b; npx vite build`.

## 6. Current state and open items (as of 2026-11-28)

- Built, type-checks, 55 tests pass, container starts and `/api/health` returns ok. **Nothing has been tested end to end with a real
  sign-in, a real Teams video, Groq, Excel or Azure DevOps work items.** Treat those paths as unverified until you try them.
- **Open item 1: add `http://localhost:8002/auth/callback` to the Entra app**, otherwise Microsoft sign-in fails on this project. An earlier
  attempt to do it with `az ad app update` was blocked by the permission check, so the owner has to add it in the Azure portal (App
  registrations > Team Pulse > Authentication > Web > Redirect URIs) or run the command themselves.
- **Tamil speech (2026-11-28):** Groq is set to `whisper-large-v3` with `WHISPER_LANGUAGE` empty, which means Whisper detects the language
  (the original code forced English). In `speech_groq.py`: unset = English, a code = that language, set-but-empty = auto-detect. The Excel text (topic, summary, decision, next action, owner) is written by Claude in **Tamil script and English only, never Tanglish**
  (`meeting_log.py` prompt, LANGUAGE rules); type, priority, status and due date stay English because the sheet uses them as fixed choices. Not tested with real Tamil audio.
- Open item 2: this folder is **not a git repository** and **has no deployment**. `render.yaml` is ready (service name `meetings-agent`)
  but nothing was pushed or created on Render. Ask before creating a repo, pushing, or deploying.
- `config.py` still contains settings for features that were removed (radar, trends, Claude accounts). They are unused and harmless.
- Team-Pulse's Render deploys use the owner's Render API key, which lives in **Team-Pulse's** `.env`, not here, on purpose.

## 7. Settings (`.env`)

Required for Meetings: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AZURE_REDIRECT_URI`, `FRONTEND_URL`, `BACKEND_PORT`,
`SESSION_SECRET` (keep it stable, meetings are encrypted with it), `MEETING_AGENT_ENABLED=true`, `CLAUDE_CODE_OAUTH_TOKEN`,
`GROQ_API_KEY`, `WHISPER_MODEL=off` (use Groq). Optional: `ALLOWED_USERS`, `AUTH_MODE`, `AZ_CLI_PATH`, `MEETING_AGENT_MODEL` (default sonnet),
`MEETING_UPLOAD_MAX_MB` (600), `MEETING_DIR`, `MEETING_RETENTION_DAYS` (90), `AZURE_SPEECH_KEY`/`AZURE_SPEECH_REGION`, `SPEECH_LOCALES`
(`en-IN,ta-IN`). `.env.example` documents them. The values were copied from Team-Pulse's `.env` (same Entra app, same keys).

## 8. Rules the owner has set (keep following them)

- **Secrets:** never print, log or commit tokens, keys or `.env` contents. Check names only. `.env` is git-ignored; keep it that way.
- **Auth:** keep the original Microsoft sign-in; do not rewrite auth.
- **Privacy:** meetings are sensitive. Keep them encrypted, per person, with retention. Do not log transcript text. Only audio goes to Groq.
- **Outward-facing actions need the owner's clear go-ahead:** pushing code, deploying, changing the Entra app, sending email, creating
  or deleting cloud resources. The harness may also block some of these (for example `az ad app update`); do not work around a
  denial, explain it and let the owner decide.
- **UI style:** Microsoft Fluent look (white, light gray, Segoe UI, blue `#0078d4`), compact, and pages fit the screen without
  scrolling where the existing page already does. Match what `MeetingsPage.tsx` does today.
- **Writes to Azure DevOps** are only done because a person asked ("Claude, create..."), as that person, and are undoable.

## 9. Working notes for Claude on this machine

- Windows 11. Shell tools: Bash (Git Bash) and PowerShell. The Bash working directory resets between calls; use absolute paths.
  Project paths contain spaces (`D:\M A D H A V A N\...`): quote them.
- Long installs or builds: run in the background and wait for the completion notice rather than sleeping.
- When editing large files with scripts, write the script to a file first; very long inline heredocs have failed before.
- Python is 3.14 on this machine; the backend venv is `backend\.venv`.
- Prefer small, exact changes. This feature was copied unchanged on purpose; if you refactor it, say so.

## 10. (MOVED OUT 2026-12-03: see section 18; kept as history) `jarvis/` folder (copied, do not edit)

`jarvis/` is an **exact copy** of the owner's other GitHub project **https://github.com/MADHAVAN-ZIPNOW/Jarvis** (branch `main`, commit `8bb228b`),
pasted here on 2026-11-28. **Never change the Jarvis code, here or in that repo;** only copy it. It is NOT part of the Meetings feature and nothing in
Meetings-Agent calls it.

What it is: a tiny scheduler. A GitHub Actions workflow (`.github/workflows/tick.yml`, every ~15 minutes) runs `run_tick.py`, which wakes the **Jarvis Memory**
service (Render service `jarvis-memory`, code in the separate repo `MADHAVAN-ZIPNOW/ELVARN`, branch `jarvis-memory`), calls `POST /api/jarvis/memory/tick`, and
sends the check-in / review / team-update e-mails through Gmail SMTP. Its secrets (`JM_URL`, `JM_OWNER_KEY`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`) live in
that repo's GitHub Actions secrets and are NOT copied here. The workflow only runs from a repository root, so inside this folder it is inert.

## 11. (MOVED OUT 2026-12-03: see section 18; kept as history) `jarvis_memory/` folder (the full Jarvis app, copied, do not edit)

`jarvis_memory/` is an **exact copy** of the full **Jarvis Memory** app from the owner's repo **https://github.com/MADHAVAN-ZIPNOW/ELVARN**, branch
`jarvis-memory` (commit `c62da30`), pasted here on 2026-11-28: 89 files, all of them from that branch's `jarvis_memory/` folder (nothing of ELVARN's own
`backend/` or `frontend-react/` exists on that branch). The owner wants **only Jarvis, not ELVARN**. **Never change this code;** copy only. The words "ELVARN" that
remain in its README, comments and test names are original and left as they are.

What it is (from its README): a personal memory assistant in the cloud. FastAPI backend (`app/`) with a React dashboard (`web/`), Neon Postgres (`migrations/`),
Groq for AI organising and speech, hourly/creative e-mails, e-mail replies, team updates, daily review, Teams-meeting notes, and a scheduler (`scheduler/`, the same
files as the `jarvis/` folder in section 10). It deploys on Render as the service `jarvis-memory` (free plan). It has its own `Dockerfile`, `requirements.txt`,
`.env.example` and `tests/`. It is **not part of the Meetings feature** and is **not wired to it**: Meetings-Agent's own code lives in `backend/` and `frontend/`.
Nothing has been installed, run or tested from `jarvis_memory/` here.

**Home of the Jarvis code (2026-11-28):** the owner wants Jarvis code to live in the **Jarvis repo, not ELVARN**. The full app was added there as `jarvis_memory/` (Jarvis commit `3d91093`,
copied unchanged from ELVARN `jarvis-memory` @ `c62da30`; the four original files in that repo were not changed). The ELVARN repo was only read, never modified. The Render service
`jarvis-memory` still deploys from the ELVARN repo (branch `jarvis-memory`); it has not been re-pointed to the Jarvis repo.

## 12. (MOVED OUT 2026-12-03: see section 18; kept as history) Jarvis and Meetings in one window (2026-11-28)

The owner wants **both apps working in one UI, all features**. Done without touching `jarvis_memory/` (still a pure copy):
- **UI:** `frontend/src/pages/MainPage.tsx` has two tabs, Meetings and Jarvis. `JarvisPage.tsx` shows the Jarvis dashboard in an iframe at `/jarvis-ui/` and warns if the
  Jarvis service is down or has no database. Both tabs stay mounted.
- **API:** `backend/app/routes/jarvis_proxy.py` forwards `/api/jarvis/*` (all methods) to the Jarvis backend (`JARVIS_URL`, default `http://127.0.0.1:8010`). It does NOT
  forward the Meetings cookie/origin, passes `X-Owner-Key` and Jarvis' answers through unchanged, and returns 503 with a clear message when Jarvis is down.
  Test: `backend/tests/test_jarvis_proxy.py` (58 tests pass in total).
- **Static:** `main.py` mounts the built Jarvis dashboard at `/jarvis-ui` (`JARVIS_UI_DIR`, default `jarvis-ui/` in the project). It is built from Jarvis' own `web/` with
  `vite build --base=/jarvis-ui/` (a CLI flag, no source change). **Git Bash gotcha:** set `MSYS_NO_PATHCONV=1` or the `/jarvis-ui/` base is rewritten to `C:/Program Files/Git/...`.
- **Docker:** a `jarvis-web` build stage, a second virtualenv `/opt/jarvis-venv` for Jarvis' packages (never mixed with the Meetings ones), and `start.sh` which starts Jarvis on
  127.0.0.1:8010 and the Meetings app on `$PORT`. The two apps use different package names (`app`) so they must stay separate processes.
- **Auth:** Jarvis keeps its own owner key (`JM_OWNER_KEY`, sent as `X-Owner-Key`, typed once in the Jarvis tab) and fails closed without it. The proxy and `/jarvis-ui/` are reachable
  without the Microsoft sign-in, but Jarvis data still needs the owner key.
- **E-mail safety:** `JM_SELF_TICK=0` (Dockerfile default and `.env`): this copy must **not** run Jarvis' own scheduled e-mails, or it would double-send next to the live Jarvis service.
- **Needs from the owner:** `DATABASE_URL` (Neon) and `JM_OWNER_KEY`. The live Jarvis on Render has both; they were **not** copied here. Using the live database from this copy means both
  see the same data; ask the owner before copying production secrets.
- **Verified:** locally with a throwaway key and no database: `/api/jarvis/health` identical direct and through the Meetings app, 401 without key, dashboard and assets 200.
  Not verified: Jarvis with a real database, and the combined Docker image (see the section below if it was rebuilt).

### 12b. Fresh database for Jarvis (2026-11-28): this is a NEW product

The owner decided Jarvis here is a **new, separate product**: it does **not** share the live Jarvis memory data. The live Neon database was tried first but Neon refused it
("account or project has exceeded the quota"), and the owner chose a fresh database anyway. The live Neon address was **removed from `.env`** (do not put it back).
- **Run everything:** `docker compose up -d --build` (see `docker-compose.yml`): `db` (Postgres 16, volume `jarvis-db`, host port **5439**, localhost only) and `app`
  (Meetings Agent + Jarvis, host port **8002**). `DATABASE_URL` for the app container is set by compose (`@db:5432`); the `.env` value (`@localhost:5439`) is for tools on the PC.
  The Docker volume `meetings-agent-data` (meetings, sessions) is `external`: it already exists.
- **Secrets in `.env`:** `JM_OWNER_KEY` (new, 48 chars, typed once in the Jarvis tab; never print it), `JARVIS_DB_PASSWORD`, `DATABASE_URL`, `JM_SELF_TICK=0`.
- Jarvis applies its own migrations (0001 to 0009) to the fresh database when it starts. Verified: `/api/jarvis/health` = ok, database true, 401 without the key, 200 with it.
- The owner will give further Jarvis settings **one by one** (mail, push, and so on); do not guess them.

## 13. (MOVED OUT 2026-12-03: see section 18; kept as history) Claude control for admins and Claude behind Jarvis (2026-11-28)

The owner gave Jarvis **Groq and Gemini** keys for its AI, and wants **Claude** as the AI too, with an **admin control like the Claude Monitor** (which person's token, auto-switch). Done
**without editing `jarvis_memory/`**:
- **How:** Jarvis (unchanged) sends OpenAI-style requests to `JM_LLM_BASE_URL`. `start.sh` points that at this app's own `POST /internal/llm/v1/chat/completions`
  (`backend/app/routes/jarvis_llm.py`). Only callers that send the Groq key (the Jarvis process) are accepted. The endpoint answers with **Claude** (Claude Agent SDK, no tools, model from
  `JARVIS_CLAUDE_MODEL`, default haiku), or forwards to **Groq** / **Gemini** with their own keys. If Claude fails it returns a normal error so Jarvis' own Gemini backup still works.
- **Admin tab "Claude"** (only for `ADMIN_EMAILS`; `GET /api/claude/me`): the Claude Monitor ported from Team-Pulse (`ClaudeDashboardPage.tsx`, `routes/claude_routes.py`,
  `services/claude_usage.py`, `claude_switcher.py`, `graph_mailer.py`, hooks in `claude/claude_code_service.py`, `config.py` copied from Team-Pulse). Admins choose whose account the app uses
  ("Use for everyone"), auto-switch at 90% (with e-mail), the model per feature (features here: **Meetings**, **Jarvis**), and **Who answers Jarvis** (Claude, Groq or Gemini, `PUT /api/claude/jarvis-provider`).
  Usage counts every Claude call from Meetings and Jarvis. Settings are in memory and reset on restart (`JARVIS_AI_PROVIDER`, `DEFAULT_CLAUDE_ACCOUNT` set the start values).
- **Env:** `SHARED_CLAUDE_TOKENS`, `ADMIN_EMAILS`, `CLAUDE_NOTIFY_TO`, `RADAR_MAIL_FROM` were copied from Team-Pulse's `.env`. `GEMINI_API_KEY` is **not** here: Gemini shows "(not set up)" until it is added.
- **Verified:** 62 tests pass; in Docker a real Jarvis memory was saved and its AI step ran through the endpoint on Claude (then deleted). **Not verified:** the Claude tab in a signed-in browser (Microsoft sign-in on port 8002 still needs
  `http://localhost:8002/auth/callback` added to the Entra app), the 90% switch and its e-mails here, and Jarvis' chat features on Claude.
- **Open questions from the owner's message (unresolved, ask before building):** Jarvis "has two UIs, desktop and mobile" and can be spoken to without the app open: the code that exists here
  is only ONE web dashboard (phone-width column, `max-width: 880px`) plus a push module for an Android app (`com.zipnow.jarvis`, Flutter) whose code is **not** in the ELVARN repo. The owner said the
  mobile-style web UI "is not good" and asked to "install it in this system". What "it" is (a desktop app? the Android app?) was not yet clarified.

**Update 2026-11-28:** `http://localhost:8002/auth/callback` **was added** to the Entra app "Team Pulse" (done with `az ad app update`, existing addresses kept). Allowed sign-in addresses now:
`http://localhost:8001/auth/callback`, `https://team-pulse-po1t.onrender.com/auth/callback`, `http://localhost:8002/auth/callback`. Open item 1 in section 6 is resolved.

## 14. Phone app changes (2026-11-30)

- **Excel/Word/PPT per call:** Word and PowerPoint are new for every call (file name = date, time, person, title). The Excel is ONE file per person ("DTEK Call Log", sheet "Call Log"): every call appends rows with Date and Time (`call_files.append_to_log`, stored at `calls/<user>/call-log.xlsx.enc`, served as the `xlsx` download of any call). The phone replaces one fixed file. Times use `CALL_TZ` (default Asia/Kolkata).
- **People (phone app, APK 1.0.14, applicationId `com.dtek.app`):** `services/circle.py` + `routes/circle_routes.py` (`/api/app/circle`): e-mail OTP connect (the other person types the code, sent through the Graph `Mailer`, app role Mail.Send is approved), per-person location sharing with pause, steps, km today, trail, screen minutes, chat with photo/video (25 MB), voice/video calls (free Jitsi room, `CALL_ROOM_BASE`). Public `/people-map` page shows Google Maps with `GOOGLE_MAPS_API_KEY` (restrict that key by HTTP referrer to the server address), falling back to OpenStreetMap. Phone side: `PlaceService.kt` (foreground location service, step counter, usage access for screen time), `CallActivity.kt`, `assets/www/people.js`. 89 backend tests pass. **Not tested on a real phone.** Real time = polling (free Render plan sleeps); no push notifications; sharing resumes when the app is opened (not at boot).

## 15. How to deploy (read this before you say "I can't deploy")

You CAN deploy. The live site is the Render service **jarvis-calls** (https://jarvis-calls.onrender.com), connected to the GitHub repo
`MADHAVAN-ZIPNOW/dtek_product1`, branch `main`, with auto-deploy ON. The Render API key is `RENDER_API_KEY` in this project's `.env`
(the line has spaces around `=`; never print it, never commit it). Use only THIS project's key and service; Team-Pulse is a different project with its own server.

1. Run the tests: `cd backend && python -m pytest -q` (use the project's Python that has pytest).
2. Commit, then `git push origin main` (the remote is `origin`, not `dtek_product1`). Render starts a deploy by itself (about 3 to 10 minutes).
3. `python scripts/render_deploy.py wait` waits until it is live; `python scripts/render_deploy.py version` shows what the site serves.
   A new phone-app version is live when `/api/app/version` shows its versionName.
4. Other commands: `status`, `deploy` (redeploy), `cancel`, `envkeys` (names only), `logs [words]`, and `setenv NAME` (the value comes from standard input).
   Setting a variable needs a `deploy` afterwards. Never print a variable's value.
5. Phone app: build `jarvis-android` (`assembleRelease`; a release build always points at https://jarvis-calls.onrender.com, since 1.0.15. Version 1.0.14 was built pointing at a PC address and showed "Cannot reach the server"), copy the APK to `downloads/DTEK.apk`
   and `dist/`, update `downloads/version.json` (versionCode and versionName must match `app/build.gradle.kts`), then commit and push as above.
6. During a deploy the app shows "server is busy" for a minute or two. That is normal.
7. If the user says "don't deploy", do not push to `main` (a push deploys). Commit locally and wait.

## 16. Waiter mode: voice orders and bills (2026-12-02)

- **What:** the phone app's **Orders** tab. A waiter taps Start shift; `ListenService` (foreground service, microphone) cuts the sound into pieces of speech and sends each to `POST /api/app/restaurant/listen`. The server reads it (Groq, in memory, audio never stored), Claude turns the words into table actions (`services/restaurant.py`: `RestaurantAgent`, ops = table, add, remove, set, bill), orders are kept per table (encrypted, per account), and a numbered bill with GST is made and printed on a **Bluetooth thermal printer** (`Printer.kt`, ESC/POS). Typing an order (`/say`) works the same.
- **Menu and prices** come from the owner's Excel (Item, Price, optional second name, Category), uploaded in the app; `indian_menu.py` has a ready menu of about 250 dishes (`/menu/indian`, sample file `downloads/DTEK Indian Menu.xlsx`). Open tables and new bills always use the latest uploaded prices. Dishes not on the menu are kept at 0 and flagged.
- **Choices the owner made:** Bluetooth thermal printer, shift mode with keywords (no push-to-talk), menu Excel uploaded in the app (not OneDrive).
- **Limits:** one account = one restaurant (all its phones share the tables). Tamil is not printable on thermal printers, so bills show English names. Always-on listening drains battery and Groq's free speech limit may run out on a long shift. Not tested on a real phone, printer or restaurant yet. Customers must be told the phone listens (the app says so).
- **Speed (2026-12-02):** plain lines (table number, "bill", "two butter naan and one paneer tikka", "change roll to grill") are understood by `quick_split` with no model at all. Only odd words and corrections go to a model: a fast Groq text model first (`RESTAURANT_AI=groq` default, `RESTAURANT_GROQ_MODEL`, default llama-3.3-70b-versatile), Claude as the backup (`RESTAURANT_AI=claude` forces Claude). Spoken lines save the plain part at once and let the model finish in the background; typed lines wait. A wrong dish is fixed by voice ("change roll to grill") or by tapping the dish name on the table card (`PUT /orders/{id}/replace`).

## 17. Business tools for the phone app (2026-12-03)

- **From each call** one extra AI step (`services/insights.py`, run through `CallAgent.think`: Groq `openai/gpt-oss-120b` then `-20b`, Claude as the backup) finds promises (mine and theirs, with due dates), objections and buying signals, competitors, appointments, quote lines, the details of the owner's **profession** (real estate, recruiting, contracting, consulting: `call_files.PROFESSIONS`, a sheet in the person's Excel and a deck colour style), a talk-ratio score and coaching tips. Stored on the call (`promises`, `insights`, `fields`, `quote`).
- **Business profile** (`services/workspace.py`, `/api/app/pro/workspace`): business name, logo, colour, GST %, payment link, profession, webhook. Quote, invoice and proposal deck use it. Quote and invoice are Word files (`quote`, `invoice` file kinds, numbers Q-YYYY-0001 / INV-YYYY-0001); the proposal deck is PowerPoint (`proposal`), drafted by AI from the call.
- **Phone:** `assets/www/pro.js` (call-card sections, Clients, Weekly, Business screen) and `Reminders.kt` (alarms for promises, a follow-up within 60 minutes of the call, a chase 2 days after a quote is marked sent, appointments one hour before, a Monday 9:00 weekly summary; survive a restart). Appointments go to the calendar through the calendar app's insert screen.
- **Client memory:** `GET /api/app/pro/clients[/{key}]` and `/clients/lookup?phone=`: a one-page AI recap per person, cached until a new call. **Weekly summary:** `/weekly` (plain counting, no AI) and `/weekly/email`. **CRM:** CSV presets `hubspot`, `zoho`, `sheets` (`/export/crm`) and a **webhook** per finished call (https and public addresses only, `workspace.public_https`; a Google Sheets Apps Script is given in the app).
- **Not built:** team view for managers, compliance mode, direct HubSpot/Zoho API connections, and a recap pop-up when a call starts. Approve-then-send already exists: the WhatsApp message is only opened for the owner to tap Send.

### 17b. For US and UK users (2026-12-03)

- **Tax, currency, dates:** the business profile has a **tax label** (GST, VAT, Sales tax) and **Tax %** (stored as `gst_percent`), a **currency** ($ £ € AED, rupees as "Rs" with Indian digit grouping) and a **date format** (DD/MM/YYYY, MM/DD/YYYY, YYYY-MM-DD). The quote, invoice and proposal deck follow them (`insights.money`, `insights.fmt_date`). The restaurant bill has the same three settings (India keeps CGST + SGST; any other label is one tax line; non-rupee bills are not rounded to a whole unit; the printer shows `GBP` and `EUR` as letters). Time is still 24-hour.
- **Recording notice:** a blocking screen asks once (region: US, UK, EU, India, other) and the answer is kept with the date and a version (`PUT /api/app/pro/consent`, `workspace.consent`). Each call card records whether the other person was told (`POST /calls/{id}/consent`) and can send them a notice message. **`CONSENT_REQUIRED=1`** (env, default off) makes the server refuse recordings until the notice is accepted: **switch it on for the public launch**. The wording is general guidance, **a lawyer should review it**.
- **Data safety:** Settings, Privacy and your data says where data is kept (the DTEK server on Render, encrypted; recordings deleted right after processing; calls removed after 90 days), who processes it (Groq, Anthropic) and offers export and delete: one client (`DELETE /api/app/pro/clients/{key}` and `/export`) or everything (`DELETE /api/app/pro/data`, the owner types DELETE). Deleting a client also takes their rows out of the old shared Excel. Jarvis memories are not deleted by this.
- **Recap pop-up when a call rings (Android only):** `CallRecap.kt`. A `PHONE_STATE` receiver finds the number (incoming, or the newest outgoing entry of the call log), asks `GET /api/app/pro/clients/lookup?fast=1&phone=` (never waits for the AI) and shows a card over the call screen with `SYSTEM_ALERT_WINDOW`. The person turns it on in Settings, Recap when a call starts (phone state and call log permissions, "Display over other apps", a switch). **iPhone does not allow anything over a call**, so the iPhone web version only has the recap inside the app. Some phones (Xiaomi, Oppo, Vivo, Samsung) need an extra "pop-up windows while running in the background" permission. **Not tested on a real phone.**
- **Decided not to build yet (owner's advice):** team view, compliance mode (needs a lawyer), direct HubSpot or Zoho connection (CSV and webhook stay).

## 18. Jarvis moved out of this project (2026-12-03)

The owner wants this project to hold **only DTEK code**. Jarvis (Memory app, scheduler, dashboard) now lives and runs on its own:
- **Code:** the repository **https://github.com/MADHAVAN-ZIPNOW/Jarvis** (branch `main`, app in its `jarvis_memory/` folder; its Dockerfile builds from that repository's root). It was byte-identical to the copy that used to be here (checked), so nothing was lost.
- **Deployment:** Render service **`jarvis-dtek`** (https://jarvis-dtek.onrender.com, free plan, Singapore), auto-deploy from that repository. Settings copied from the DTEK service (names: `DATABASE_URL`, `JM_OWNER_KEY`, `GROQ_API_KEY`) plus `JM_SELF_TICK=0` and `JARVIS_TIMEZONE`. It uses **the same Postgres database** as DTEK (its own tables), so everything saved in Jarvis so far is kept. Its own sign-in is the owner key, typed once in its dashboard. Verified: health ok with database, 401 without the key, 200 with it.
- **Removed from DTEK:** the folders `jarvis/` and `jarvis_memory/`, the `/api/jarvis` proxy and the internal AI endpoint for Jarvis, the Jarvis tab of the web app, the "who answers Jarvis" admin setting, the Jarvis build stages of the Dockerfile and `start.sh`, and the optional "save every call as a Jarvis memory" step. They are still in the git history of this repository if ever needed.
- **Jarvis' AI** is now its own Groq key (and Gemini if added); it no longer borrows DTEK's Claude connection, so "Claude answers Jarvis" is gone.
- **Left in the DTEK Render service** (harmless, DTEK ignores them, delete when convenient): `START_JARVIS`, `JM_OWNER_KEY`, `JM_SELF_TICK`, `JARVIS_AI_PROVIDER`, `JARVIS_CLAUDE_MODEL`.
- The Android app is still in the folder `jarvis-android/` with the package `com.zipnow.jarvis` (old names only; it is the DTEK app).

## 19. Own database and no files on the server (2026-12-07)

- **Why:** Neon (the shared project "DTEK") ran out of its 5 GB monthly network transfer. The old database was shared by jarvis-calls (this app), jarvis-dtek, dtek-internalportal, dtek-ecommerce and azure-devops-pr-assistant. Most of the traffic was this app reading every stored Word/PowerPoint/Excel blob when it listed calls.
- **Code (commit "Server keeps only notes"):** Word, PowerPoint, Excel, quote, invoice and proposal are **made when the phone asks** and are **not saved** (`services/doc_files.py`, `CallStore.get_log` rebuilds a person's Excel from their calls, the proposal text is kept in `call["proposal"]`). `storage.items(prefix, suffix)` only downloads the notes (`.json.enc`). Older stored files are still read if they exist.
- **Database:** DTEK now has its **own free Neon project** (`round-bar-09013878`, `DATABASE_URL` on the jarvis-calls Render service; the value is not in the repo). It holds accounts, call notes, People, Orders and business profiles (about 2 MB), encrypted as before. Copied from the old database on 2026-12-07; the 180 stored file blobs were left behind (one old proposal deck cannot be rebuilt: make it again). The DTEK table `app_blobs` was then **emptied in the old database**; the portal, e-commerce and Jarvis data there were not touched.
- **Neon CLI:** `neon init` was run once; its files (`neon.ts`, `package.json`, `node_modules`, `.neon`) are excluded locally in `.git/info/exclude` and are not used by the Python server.
- **Open:** the new connection string was pasted in a chat; rotate the Neon password (then update `DATABASE_URL` on Render). Jarvis (own repo) still uses the old shared database.

## 20. WeCare4U candidate sheet: one login only (2026-12-10, app 1.0.50)

- **Who:** only the login in `CANDIDATE_SHEET_USERS` (default `info.wecare4u.in@gmail.com`). Every other login is untouched (`candidate_sheet.enabled_for`; the call gets `candidate_sheet: true` only for that login).
- **What:** after each finished call one AI step (`services/candidate_sheet.py`, `extract`) reads name, age, mobile, qualification, experience, salary, roles, part/full time, Chennai areas, hours, food/stay, joining. Plain rules (`evaluate`) follow the owner's "Candidate Recruitment Evaluation Criteria" (pasted 2026-12-10) and give 10 evaluation columns + Overall Category: **Green / Yellow / Red / Pending Evaluation / Pending Confirmation**. The numbers (30K, 35K, age 40/50, 3 years) are constants at the top of that file. Earlier calls with the same person are merged first (`merge`), so a later call completes a pending evaluation.
- **Sheet:** the owner's own Google Sheet (Sheet1, header row 3). The server cannot write to Google directly, so a **Google Apps Script web app** inside the sheet does it (`docs/wecare4u_sheet_script.gs`, setup in `docs/wecare4u_sheet_setup.md`). It fills only EMPTY cells (existing candidate found by mobile), adds new candidates under the last one in the same banding, colours the Candidate Name cell (green `#38761d`, the owner's own green; yellow; red) with a cell note, adds the evaluation columns at the right once, and never writes the same call twice. A category it wrote as "Pending ..." may be replaced when the details arrive.
- **Env (Render, service jarvis-calls):** `WECARE_SHEET_URL` (the Apps Script web app address; only script.google.com is ever called) and `WECARE_SHEET_TOKEN` (shared secret, also pasted in the script). Until both are set, calls are only evaluated and kept on the call (`call["candidate"]`, `call["sheet"]` = last delivery result). Only the sheet values and the evaluation are sent, never the transcript or summary.
- **Open:** the Apps Script must be deployed by the owner (needs their Google sign-in); not tested against the real sheet; not tested with real calls.

**Update 2026-12-10 (after the first real test):** the 10 evaluation columns were dropped from the sheet. The category now shows only as the colour of the Candidate Name cell (yellow = black letters, green and red = white letters like the sheet's own green) with the reason in the cell note. The only new column is **Duty Hours (12 / 24)** (`duty_hours`). The Remarks / Notes text is written as "Candidate: ..." / "Recruiter: ..." lines (who said what). The script has a one-off `removeEvaluationColumns()` to delete the old columns. The name prompt now looks for the other person's name. **Update visibility:** `downloads/version.json` + `DTEK.apk` are the public build (1.0.49); `version-wecare.json` + `DTEK-wecare.apk` (1.0.50) are offered by `/api/app/version` only to logins in `CANDIDATE_SHEET_USERS`. Next normal release for everyone: put it in `version.json`/`DTEK.apk` as before.

## 21. New Render account (2026-12-11)

The old Render workspace ("M A D H A V A N's workspace") was **suspended: free bandwidth of the Hobby plan (5 GB a month, 6.47 GB used), no card on file**. All 20 services there are down (billing). The server **jarvis-calls was recreated in a new workspace** ("M A D H U's workspace", key `RENDER_API_KEY2` in `.env`; `RENDER_API_KEY1` is the old account) at **https://jarvis-calls-e6lp.onrender.com**, same repo, same settings (copied from the old service through the API, values never printed), database unchanged (Neon). The phone app **1.0.51** (code 52) points at the new address; apps up to 1.0.50 still point at the old one and **cannot update themselves**: people must install 1.0.51 from `https://jarvis-calls-e6lp.onrender.com/get`. `scripts/render_deploy.py` uses the new key and address. The WeCare-only update gate (`version-wecare.json`) is no longer used. The new workspace has the same 5 GB limit: watch bandwidth (APK downloads, 18 MB each, are the likeliest big item).

**Update 2026-12-11 (WeCare4U, after the first real call):** (1) for that login only, **Gemini listens to the whole call** (`services/speech_gemini.py`, model `CANDIDATE_GEMINI_MODEL` default `gemini-3.5-flash`, `CANDIDATE_STT=groq` turns it off) and writes the who-said-what dialogue; any failure falls back to Groq + Claude. (2) **Name = the phone's saved contact name** (unless it is only a number); the AI-heard name is used only when there is no contact name. (3) **Remarks / Notes = a short summary of what the recruiter said and what happens next** (English + Tamil), never repeating what is in the other columns. (4) **Colour:** a limitation that was really said (full-time only, food/stay needed, age, ...) gives Yellow or Red even when something such as salary is still missing; only a would-be Green stays "Pending Evaluation" (no colour) until the details are known.
**Noise (2026-12-11):** for that login Gemini gets a second, stronger-cleaned copy (`call-voice.mp3`: speech band 120-6500 Hz, `afftdn` denoise, `dynaudnorm`, `loudnorm`; `extract_audio(..., strong=True)`); if the clean-up fails the normal copy is used. Gemini is told to ignore background voices/TV/music and write `[unclear]` instead of guessing; its text is not used when it is more than 2.5x longer than what Groq heard (likely invented). The full who-said-what conversation goes only into the person's own Excel (Conversation sheet), Word and PowerPoint; the WeCare Google sheet gets the short remarks only. **Not tested on real noisy audio: the server's ffmpeg filters (`afftdn`, `loudnorm`) were not run locally.**

**Call clarity and length (2026-12-11, app 1.0.52, every login):** each call gets `call["clarity"] = {level: clear | partly | noisy, percent}` (`call_files.clarity_of`, from the seconds without readable speech and the `[unclear]` parts). It shows on the call card (chip when partly/noisy) with the call length (`call["duration"]`, falling back to the recording length), in the person's Excel (Conversation sheet, column "Clarity" ✓ ~ ✗), as a coloured line in the Word file and on the first PowerPoint slide. A noisy call shows one line ("too noisy to write word for word, play the recording") instead of half-broken sentences; turns that are only `[unclear]` are hidden. The old "seconds had no readable speech" note is gone. Summary, remarks and rows must never mention audio quality (prompt rules in `call_agent.py` and `candidate_sheet.py`). Note: `test_every_call_adds_rows_to_the_same_excel_but_gets_its_own_word_and_powerpoint` fails now and then in a full run and passes alone (timing).

**Remarks (2026-12-11):** for the WeCare4U sheet the Remarks / Notes hold only a short summary of what the CANDIDATE said (key unique points, English + Tamil), never the recruiter's words and nothing already in another column.

**2026-12-11 (sheet failures and app 1.0.53):** every delivery to the WeCare4U sheet failed for hours with the script's answer "The coordinates of the target range are outside the dimensions of the sheet": the owner had deleted the columns at the right, so the sheet had no spare column for the new header. The script now grows the sheet (`insertColumnsAfter` / `insertRowsAfter`). **The owner must paste the new `data/wecare4u_sheet_script.READY.gs` and deploy a new version.** Server side: `CallAgent.retry_sheet` resends deliveries that failed in the last 3 days (oldest first, at most every 10 minutes, triggered when that login lists its calls), and each delivery writes a log line "Candidate sheet: call ... | category | colour | sent | answer" (no personal text; read it with `render_deploy.py logs "Candidate sheet"`). App 1.0.53: "Add a recording" accepts several files (`pickRecordings` + `uploadPicked` natives, "Uploading 1 of 3"), and a processing card shows the file name (`label`). The Excel-download test `test_every_call_adds_rows...` is flaky (timestamp inside the file), not a real failure.
