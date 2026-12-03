# Meetings Agent

The **Meetings** feature of Team Pulse as its own project. It is the same code, with everything else (PR Assistant, Problem Radar,
Google Trends, Claude Monitor) removed.

What it does:

- **Teams meetings:** reads your Teams calendar and downloads the meeting recording (or transcript) through Microsoft Graph.
- **Speech-to-text:** turns the video's audio into text with **Groq** (or a local Whisper model).
- **Claude:** reads the transcript, writes the summary and decides which Azure DevOps **work items** to create.
- **Azure DevOps:** creates, links and can undo the work items, in the project you pick, with *your* access.
- **Excel:** writes the meeting log into your own Excel file (OneDrive) through Microsoft Graph.
- **Automatic mode:** optionally watches your Teams calendar and processes finished meetings by itself.

## Jarvis

Jarvis Memory is a separate product with its own repository (https://github.com/MADHAVAN-ZIPNOW/Jarvis) and its own Render service
(https://jarvis-dtek.onrender.com). This project no longer contains or runs any Jarvis code.

## Access: who signs in and how

Everything is done as the signed-in person, nothing is shared:

| Needed for | Comes from |
|---|---|
| Azure DevOps (projects, work items) | the person's Microsoft sign-in token, or their own `az login` (Azure CLI) |
| Teams video / transcript, Calendar | Microsoft Graph, through **Sign in with Microsoft** (Entra app "Team Pulse") |
| Excel file | Microsoft Graph `Files.ReadWrite`, same sign-in |
| Summaries, work-item planning | Claude (`CLAUDE_CODE_OAUTH_TOKEN`) |
| Speech-to-text | Groq (`GROQ_API_KEY`) |

The Azure CLI cannot reach Teams or Excel (its token has no Graph Teams or Files permissions), so Teams video and Excel need the
Microsoft sign-in. With `AUTH_MODE=az_login` you sign in with `az login` instead; Azure DevOps and uploaded meeting files
work, but Teams and Excel do not.

## Run it on your PC

Needs Python 3.11+, Node 20+, ffmpeg (for video), and the Azure CLI (`az`) if you use `az_login`.

```powershell
# 1. settings: .env is already filled from Team-Pulse; otherwise copy .env.example to .env and fill it in
# 2. backend (port 8002)
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8002
# 3. frontend (port 5181), in another terminal
cd frontend
npm install
npm run dev
```

Open <http://localhost:5181>.

**Ports:** this project uses 8002 (backend) and 5181 (frontend), so it can run at the same time as Team Pulse (8001 and 5180).
The Entra app "Team Pulse" must allow the sign-in address `http://localhost:8002/auth/callback`. Add it once in the Azure portal
(App registrations > Team Pulse > Authentication > Web > Redirect URIs), or with
`az ad app update --id <client-id> --web-redirect-uris <all addresses>` (list every address: the command replaces the list).

## Deploy

`render.yaml` and the `Dockerfile` build one container (UI + API + Claude Code CLI + Azure CLI + ffmpeg). On Render, set the
secrets it asks for, and add `https://<service>.onrender.com/auth/callback` to the Entra app's redirect addresses.

## Tests

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```
