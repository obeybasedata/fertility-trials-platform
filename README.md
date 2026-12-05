# Fertility Trials Intelligence — local starter

This project has a Next.js dashboard and a FastAPI backend. The USA ClinicalTrials.gov agent can collect fertility-related drug/biologic trials from 2015 onward and persist them locally in SQLite.

## Run on Windows

### Backend (PowerShell terminal 1)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

If you have not created the virtual environment yet:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Backend docs: http://127.0.0.1:8001/docs
Health check: http://127.0.0.1:8001/health

### Frontend (PowerShell terminal 2)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. `frontend/.env.local` should contain:

```env
NEXT_PUBLIC_API_URL=http://127.0.0.1:8001
```

## Collect and view trials

1. Keep both backend and frontend terminals running.
2. In the website, click **Run USA agent**.
3. The agent fetches and filters candidate studies, then upserts the accepted records into `backend/data/trials.sqlite3`.
4. Browse the **Trials data** table, search by ID/title/sponsor/condition/intervention, filter by status/phase/industry sponsor, open a record's details, or export the matching records to CSV.

The prior prototype's results were not persisted. Run the USA agent again in this updated version to populate the database. SQLite is created automatically on first startup; no database server or CT.gov API key is required.

## Sponsor filtering, full source records, and update history

- Use the sponsor dropdown in Trials Data to filter to a sponsor; it also filters CSV export.
- View displays the normalized trial summary and every field from the complete ClinicalTrials.gov API record in readable, labeled sections. The original source JSON remains available separately.
- The Update History tab stores first-seen/baseline snapshots and future changes. Each update event shows changed fields with old and new values; complete snapshots remain available for review.
- Existing rows in an older database are treated as a baseline the first time the updated agent syncs them. This version cannot recover historical versions that were never saved before this feature was installed.
- Daily sync is scheduled for **12:00 AM Asia/Kolkata**. If the backend was off at midnight, it schedules a catch-up sync shortly after startup if no sync has completed that day.
- The backend must be running and the computer awake/connected for the schedule to execute. If Windows sleeps or is powered off, start the backend again; the catch-up check will run.
- No change event is created when a registry record is identical to the stored source snapshot. When changed, the history event captures previous and current snapshots and the changed source paths.

## Daily sync dependency

Install the added APScheduler dependency using `pip install -r requirements.txt`. The schedule is local to this backend process; for reliable operation, keep the backend running or configure Windows Task Scheduler to start it when you log in.

## Free public deployment with GitHub Pages

This project can run at no hosting cost as a static GitHub Pages site. GitHub Actions performs the CT.gov sync, rebuilds the website, and publishes the updated JSON dataset and history. No paid backend service is used.

### Important visibility and schedule details

- On GitHub Free, a GitHub Pages site requires a **public repository**. The source, published trial records, and update history in that repository will be visible to everyone. The trial information comes from the public ClinicalTrials.gov registry. Do not add `.env.local`, credentials, or other private files.
- GitHub Actions schedules the update for **12:00 AM India time** (`18:30 UTC`). GitHub may delay scheduled workflows during busy periods; it is not a guaranteed exact-time scheduler.
- GitHub automatically disables scheduled workflows in public repositories after 60 days without repository activity. The owner can re-enable the workflow or start it manually from the repository's **Actions** tab.
- The workflow rebuilds a temporary SQLite database from the published JSON state each run, then exports the updated trials and old/new history back to JSON. It does not commit a growing SQLite database file.

### Publish

1. Create a **public** GitHub repository named `fertility-trials-platform`.
2. Push the project source and the existing `frontend/public/data` JSON files. Keep `backend/data`, `.venv`, `frontend/node_modules`, `frontend/.next`, and `frontend/.env.local` out of the repository. The current SQLite database stays on your PC.
3. In the repository, open **Settings → Pages** and choose **GitHub Actions** as the build and deployment source.
4. Open **Actions → Update trials and deploy GitHub Pages** and select **Run workflow** for the first publication. This syncs the existing 227 saved trials against CT.gov, creates baseline/history snapshots, then deploys the website.
5. The site URL will be `https://<your-github-username>.github.io/fertility-trials-platform/`.

The website filters and searches the published dataset, displays full source records, compares old/new values, and exports matching trials as CSV. The **Sync history & run logs** link opens GitHub Actions, where the repository owner can manually run or inspect the nightly workflow.

## API endpoints

- `GET /health`
- `GET /api/registries`
- `GET /api/stats`\n- `GET /api/sponsors`\n- `GET /api/scheduler`\n- `GET /api/sync-runs`\n- `GET /api/history`\n- `GET /api/trials/{registry_id}/history`
- `GET /api/trials?q=&registry=&status=&phase=&industry_only=&limit=&offset=`
- `GET /api/trials/{registry_id}` (includes full raw registry JSON)
- `GET /api/trials/export.csv` (exports all records matching the filters)
- `POST /api/sync/clinicaltrials.gov?limit=100&start_year=2015`

The SQLite database and collected trial data are local to this project folder. The other registry agents (ChiCTR, China Drug Trials, CTIS, EudraCT) remain planned and are not implemented in this stage.
