# WeCare4U candidate sheet: one-time setup (about 3 minutes)

What it does: after every finished call of the login `info.wecare4u.in@gmail.com`, the app writes the candidate into the Google Sheet
"WeCare4U | Recruitment & Candidate Tracking" and rates them Green / Yellow / Red by the recruitment evaluation criteria.
Nothing already in the sheet is changed: only empty cells are filled.

1. Open the sheet. Click **Extensions > Apps Script**.
2. Delete the sample code, paste the whole file `data/wecare4u_sheet_script.READY.gs` (it already contains the secret), click **Save**.
3. Click **Deploy > New deployment**, the gear icon > **Web app**.
   - Execute as: **Me**
   - Who has access: **Anyone**
   - Click **Deploy**, allow the permissions (Advanced > Go to project > Allow).
4. Copy the **Web app URL** (starts with `https://script.google.com/macros/s/...`). Send it to Claude (or set `WECARE_SHEET_URL` on the Render service
   `jarvis-calls` yourself) and deploy. The first call after that adds the 10 evaluation columns and fills the row.

Changing the script later: **Deploy > Manage deployments > edit > New version** (the URL stays the same).
The secret (`WECARE_SHEET_TOKEN`) must be the same in the script and on the server. Never share it.
