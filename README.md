# Fertility Trials Intelligence — local starter

This project has a Next.js dashboard and a FastAPI backend. The ClinicalTrials.gov agent collects USA fertility-related drug/biologic trials from 2015 onward. The Europe agent collects current EU/EEA CTIS records and legacy EudraCT records into the same normalized SQLite model.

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

1. Keep the backend and frontend running for the local dashboard.
2. Open the backend API docs at `http://127.0.0.1:8001/docs`.
3. Run `POST /api/sync/clinicaltrials.gov` for USA records or `POST /api/sync/europe` for the combined CTIS + EudraCT collection. You can also run each Europe source separately with `/api/sync/ctis` and `/api/sync/eudract`.
4. To refresh the local static dashboard JSON files, run this from the backend folder:

   ```powershell
   python -m app.sync_job
   ```

5. Browse the dashboard. The registry dropdown filters the combined USA and Europe dataset; search, sponsor/status/phase filters and CSV export continue to work.

SQLite is created automatically on first startup; no database server or ClinicalTrials.gov API key is required. The static sync merges the latest published JSON dataset into SQLite first, so it does not discard the newer public dataset if the local database has fewer records. CTIS is public and keyless. The legacy EudraCT source uses its public HTML search pages because EMA does not provide an external API.

## Sponsor filtering, full source records, and update history

- Use the sponsor dropdown in Trials Data to filter to a sponsor; it also filters CSV export.
- View displays normalized trial summaries and source fields. ClinicalTrials.gov and CTIS keep their source JSON payloads; EudraCT retains the parsed public trial-page text and table fields for review.
- The Update History tab stores first-seen/baseline snapshots and future changes. Each update event shows changed fields with old and new values; complete snapshots remain available for review.
- Existing rows in an older database are treated as a baseline the first time the updated agent syncs them. This version cannot recover historical versions that were never saved before this feature was installed.
- ClinicalTrials.gov sync is scheduled for **12:00 AM Asia/Kolkata**. Europe (CTIS + EudraCT) sync is scheduled for **12:30 AM Asia/Kolkata**. If the backend was off, each source group schedules its own startup catch-up when no successful sync has completed that day.
- The backend must be running and the computer awake/connected for the schedule to execute. If Windows sleeps or is powered off, start the backend again; the catch-up check will run.
- No change event is created when a registry record is identical to the stored source snapshot. When changed, the history event captures previous and current snapshots and the changed source paths.

## Daily sync dependency

Install the added APScheduler dependency using `pip install -r requirements.txt`. The schedule is local to this backend process; for reliable operation, keep the backend running or configure Windows Task Scheduler to start it when you log in.

## Free public deployment with GitHub Pages

This project can run at no hosting cost as a static GitHub Pages site. GitHub Actions syncs ClinicalTrials.gov and the Europe agent (CTIS + legacy EudraCT), rebuilds the website, and publishes the combined JSON dataset and history. No paid backend service is used.

### Important visibility and schedule details

- On GitHub Free, a GitHub Pages site requires a **public repository**. The source, published trial records, and update history in that repository will be visible to everyone. The trial information comes from public clinical trial registries (ClinicalTrials.gov, CTIS and EU CTR/EudraCT). Do not add `.env.local`, credentials, or other private files.
- GitHub Actions schedules the update for **12:00 AM India time** (`18:30 UTC`). GitHub may delay scheduled workflows during busy periods; it is not a guaranteed exact-time scheduler.
- GitHub automatically disables scheduled workflows in public repositories after 60 days without repository activity. The owner can re-enable the workflow or start it manually from the repository's **Actions** tab.
- The workflow rebuilds a temporary SQLite database from the published JSON state each run, syncs USA and Europe, then exports the updated trials and old/new history back to JSON. It does not commit a growing SQLite database file.

### Publish

1. Create a **public** GitHub repository named `fertility-trials-platform`.
2. Push the project source and the existing `frontend/public/data` JSON files. Keep `backend/data`, `.venv`, `frontend/node_modules`, `frontend/.next`, and `frontend/.env.local` out of the repository. The current SQLite database stays on your PC.
3. In the repository, open **Settings → Pages** and choose **GitHub Actions** as the build and deployment source.
4. Open **Actions → Update trials and deploy GitHub Pages** and select **Run workflow** for the first publication. This syncs the existing published dataset against ClinicalTrials.gov and the Europe registries, creates baseline/history snapshots, then deploys the website.
5. The site URL will be `https://<your-github-username>.github.io/fertility-trials-platform/`.

The website filters and searches the combined USA and Europe dataset (including a registry filter), displays full source records, compares old/new values, and exports matching trials as CSV. The **Sync history & run logs** link opens GitHub Actions, where the repository owner can manually run or inspect the nightly workflow.

## Drug profiles: researched facts and on-site editing

Each drug profile shows a field grid (INN, company, class, mechanism, route, regulatory status, patents, efficacy and safety signals …), milestones, efficacy/safety results and the trials. Every value is labelled:

- **Automatic** – from the FDA label (openFDA), Drugs@FDA and ChEMBL, refreshed monthly by the nightly job (`backend/app/drug_info.py`).
- **Researched** – from `backend/data/drug_research.json`, every field with a source link (EMA EPARs, Drugs@FDA, publications). Edit this file to add drugs or facts.
- **Edited** – changed on the website by a signed-in editor. Edits never overwrite: each one is a new row, so the full history is kept.

### Turn on editing (free Supabase project, about 10 minutes)

1. Create a free project at supabase.com.
2. In the project: **SQL Editor → New query**, paste `supabase/schema.sql`, click **Run**.
3. **Authentication → Sign In / Providers**: turn off *Allow new users to sign up*. Then **Authentication → Users → Add user** for each editor (email + password).
4. **Project Settings → API**: copy the *Project URL* and the *anon public* key.
5. In GitHub: **Settings → Secrets and variables → Actions → Variables → New repository variable**: `SUPABASE_URL` and `SUPABASE_ANON_KEY`.
6. Run the workflow (Actions → Update and deploy → Run workflow). An **Editor sign-in** button appears in the top bar.

The anon key is meant to be public; the row-level security rules in the schema let everyone read edits but only signed-in editors add them. Without these variables the site stays read-only.

**What editors can do on a drug page** (after signing in): edit or **remove** any profile field; add, hide and
restore milestones, efficacy/safety results, trials linked to the drug, company news and upcoming events;
mark any field or section **Verified** or **Needs correction** with a note (the bar at the top shows how much of
the profile is verified). Every action is a new row, so nothing is lost: **Hidden entries** restores what was
hidden, **Edit history** shows who changed what and when.

Already set up Supabase before December 2026? Run `supabase/schema.sql` once more (it only adds what is
missing) so editors can also add trials, news and upcoming events.

## Exact daily start (recommended)

GitHub starts scheduled workflows late when it is busy (often by hours) and occasionally skips them. The
workflow therefore has three safety layers:

1. **Outside scheduler (exact time).** A free cron service calls the GitHub API every night; GitHub starts
   such runs right away, like the "Run workflow" button.
   - GitHub → your profile picture → Settings → Developer settings → Personal access tokens →
     **Fine-grained tokens** → Generate new token. Repository access: *Only select repositories* →
     `fertility-trials-platform`. Permissions: **Actions: Read and write** (nothing else). Pick an expiry
     date and put a reminder in your calendar to renew it.
   - In the cron service (for example cron-job.org), create a daily job at **00:05 IST** (Asia/Kolkata):
     - Method `POST`, URL `https://api.github.com/repos/obeybasedata/fertility-trials-platform/actions/workflows/update-and-deploy.yml/dispatches`
     - Headers: `Accept: application/vnd.github+json`, `Authorization: Bearer <your token>`, `X-GitHub-Api-Version: 2022-11-28`
     - Body: `{"ref":"main","inputs":{"force":"false"}}`
   - A successful call returns HTTP 204 and a new run appears on the Actions tab within a minute.
   - The token can only start this workflow. If it leaks, revoke it on the same settings page.
2. **GitHub's own schedule as backup** — 12:00 AM, 6:53 AM and 12:11 PM IST. The first run of the day
   (from any trigger) syncs the registries; later ones see that today's sync is done, skip the 15-minute
   sync and only rebuild the site. Clicking "Run workflow" by hand always syncs (the *force* box is ticked).
3. **Missed-day alert** — `sync-watchdog.yml` checks twice a day and opens a GitHub issue labelled
   `sync-missed` when there has been no successful sync for 30 hours; it closes the issue after the next
   good sync. GitHub e-mails you about new issues in your repository.

When code is pushed on a day that was already synced, the run re-publishes the saved data with the new
code (`python -m app.sync_job --export-only`, about 2 minutes) instead of syncing again.

## Manual sync from the website

Editors can start a sync on the **Agents** page: *Sync everything now*, or *Sync now* on one agent
(each registry, the news agent, PubMed papers, drug information). The page shows the waiting and running
syncs, who started each, and offers a reload when one finishes. Under the hood the site asks the Supabase
Edge Function `run-sync` (`supabase/functions/run-sync/index.ts`), which checks that the person is an
editor, records the request in `public.sync_requests` and starts the GitHub workflow with
`agents=ctis,news` (or `all`). The workflow runs `python -m app.sync_job --only <agents>`; agents not
named keep their saved data and last results. Free on Supabase's and GitHub's free plans; at most
6 manual syncs an hour.

One-time setup (about 10 minutes):

1. **Database table.** Supabase → SQL Editor → run `supabase/schema.sql` again (section 8 adds
   `sync_requests`; the rest is left as it is).
2. **GitHub token.** GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token:
   *Only select repositories* → `fertility-trials-platform`, permission **Actions: Read and write**,
   nothing else. (The token from "Exact daily start" can be reused.)
3. **Store it in Supabase, never on the site.** Supabase → Edge Functions → Secrets → add
   `GH_SYNC_TOKEN` = the token. Only the function can read it.
4. **Deploy the function.** Supabase → Edge Functions → *Deploy a new function* → *Via editor* →
   name `run-sync` → paste `supabase/functions/run-sync/index.ts` → Deploy. Keep *Verify JWT* on.

Without these steps the Agents page says that manual sync is not switched on yet; the nightly sync is
not affected. Syncs can always be started by hand on GitHub too: Actions → "Update trials and deploy
GitHub Pages" → Run workflow (the *agents* box takes `all` or a list such as `ctis,news`).

## Companies, follow, weekly digest, Excel (Phase 1)

- **Companies** (`/companies/`, `/company/?id=`): every sponsor becomes one company, however the
  registries spell it (`backend/app/companies.py`; hand-checked spellings in
  `backend/data/sponsor_aliases.json`, the industry sheet in `company_sources.json`).
- **Follow**: signed-in users follow trials, drugs, companies and saved searches (trials page,
  after filtering). Stored in the Supabase `follows` table; see **Watchlist** in the top bar.
  Only addresses in the `editors` table may change drug profiles; other accounts can only follow.
  Make someone an editor in the SQL Editor: `insert into public.editors (email) values ('name@example.com');`
- **Weekly digest** (`.github/workflows/weekly-digest.yml`, Mondays 08:47 IST): one email per user
  (Resend) and a team summary (Slack). Settings in GitHub: variable `SUPABASE_URL`, secret
  `SUPABASE_SERVICE_ROLE_KEY`, secret `RESEND_API_KEY` + variable `DIGEST_FROM`, secret
  `SLACK_WEBHOOK_URL`. Without them the job only writes previews (download them from the run page).
- **Excel export** on the trials, drugs, companies, news, change history and company pages.

## Company news agent

**Newswires (checked 16 Dec 2026).** GlobeNewswire is read for every company: the agent scans its public
news sitemaps (listed in its robots.txt) for release headlines that name a company in the sheet (its name, the
names the registries use, a short name in brackets such as "GSK", or `wire_names` in
`company_sources.json`, e.g. Antev → Medicus Pharma), then reads those release pages under the same
product-news rule. GlobeNewswire's search pages are not used (robots.txt disallows them).
When a GlobeNewswire release page cannot be read from the nightly runner (e.g. HTTP 403) the release is
judged on its headline from the sitemap, kept with its link and marked "Headline only"; the page is tried
again on the next nights and the summary is added once it can be read.
A company's own trial drugs that are not in the drug catalogue (e.g. Teverelix, FB-301, LY01021) and trial
names written at the start of the registry title ("PRECISION-E2: …") are matched too, in that company's own
news only. Press releases published as PDF files are read in full.
PR Newswire is not read: its terms of use forbid robots, data mining and commercial use. Business Wire is not
read: its terms allow reading and RSS feeds but forbid commercial use without its written consent. Either can
be added once the newswire gives written permission or a licensed feed.

**Status rule (client decision, 18 Dec 2026).** When the registry still shows a trial as "Not yet recruiting"
but the sponsor's news says the first patient was enrolled or dosed ("first patient dosed", "enrolled its first
patient", "first participants randomised", "first-patient-in"), the site shows the trial as Recruiting. The
trial page says so, quotes the sentence, links the release and gives the registry's own status, which the
database keeps. Plans ("expects to dose the first patient in Q2"), "initiates", "launches" and authorisations
to proceed do not count. The news must name the trial (number or name), or the company's own trial drug when
that drug is studied in only this trial and the news is not older than the trial's registration. When the
registry itself changes status, its value is shown again. Code: `backend/app/status_rules.py`.

**Scope rule (client decision, 16 Dec 2026): only product news is captured.** An article is kept when its
headline names a tracked drug or trial, or reports a product or trial event: results, an approval or filing,
a launch, a trial step, conference data, or a licensing / commercialisation deal for a product. Funding
(including grants), investor events and financial results are captured when they are about a tracked drug or
trial (named in the headline, near the top of the release, or more than once), for example "proceeds will
advance nolasiban into Phase 3"; not when they are only company business. Not captured, even when a drug or
trial is mentioned in the text: awards and rankings, CEO / board / management changes, blog posts and patient
education, interviews and opinion pieces, trade-show visits, and company takeovers. The rule lives in `is_product_news()` in
`backend/app/news_agent.py` and applies to saved articles too.

`backend/app/news_agent.py` reads the press-release and investor pages listed in
`backend/data/company_sources.json` (built from the "Fertility industries QC" sheet) after each
nightly sync. It keeps an article only when it names one of our trials (NCT / EudraCT / CTIS
number, or the trial acronym in the sponsor's own news) or one of our drugs (name, brand or
research code) in a fertility context, tags it (results, regulatory, launch, ...) and pulls out
forward-looking dates ("topline data expected in Q2 2027"). Estimated completion dates of running
trials are added from the registries. Output: `frontend/public/data/news.json`, shown on the trial
pages, drug profiles, the News page and the Agents page.

- Run it alone: `cd backend` then `python -m app.news_agent` (`--no-fetch` re-checks saved news only).
- Each night only articles not read before are fetched (up to 30 per company).
- To add or fix a company, edit its `press_pages` / `investor_pages` in `company_sources.json`.
- If a company's own site blocks automated readers (HTTP 403) or cannot be reached, the agent reads its
  releases from `alt_sources` (other public pages where it publishes them, e.g. its PR Newswire or
  GlobeNewswire company page, or a second company domain) and then tries those newswires by name.
  It never tries to get around a block.
  A page built entirely by JavaScript shows "No articles found" on the Agents page; give the
  company's RSS feed URL or a plain press-release list instead.

**Investor presentations (slide decks).** After the news pages, `backend/app/deck_reader.py` looks on each
company's `investor_pages` (and the "Presentations" page they link to) for PDF decks: links whose text or file
name says presentation, slides, deck, R&D day, corporate overview, pipeline …; annual reports, governance
documents and similar PDFs are skipped. Each night it downloads the newest three decks per company that it
has not read yet (decks from the last two years, at most 40 MB each), extracts the text of every slide
(`pypdf`) and keeps the lines that name one of our drugs (name, brand, research code) or trials (number or
acronym) together with a phase, a milestone or a date, e.g. "FE 999049 · Phase 3 RAINBOW · Topline data
expected H2 2027". Each line is stored with its slide number and the deck's link, shown on the trial and drug
pages and on the News page, and its dates are added to "Coming up". Only these short lines are kept; the
deck itself stays on the company's site. Slides that are only pictures (no text layer) cannot be read
without OCR; their count is shown on each deck. Decks already read are not downloaded again (raise
`DECK_RULES_VERSION` to re-read them after changing the rules).

**Annual and interim reports.** The same reader also reads company reports (annual, interim, quarterly,
10-K/20-F as PDF) found on the investor pages: one new report per company per night (up to 80 MB and 400
pages), keeping the same kind of lines about our drugs and trials with their page numbers. Governance,
sustainability and similar PDFs are skipped. On the site these show as "Company report".

**Conference abstract books.** `backend/app/abstract_books.py` reads an abstract book (PDF), splits it into
abstracts by their codes (O-001, P-123 …) and keeps those naming a tracked drug or trial: meeting, code, title,
page, one sentence of the results and a link to the page. Books the publisher allows to be read automatically
are listed in `backend/data/abstract_books.json` and read once by the nightly job. A book downloaded under the
team's own access is read on a computer with
`python -m app.abstract_books <book.pdf> --meeting "ESHRE 2026" --link <where it is published>`;
commit `frontend/public/data/abstract_book_extracts.json`, never the PDF.

**Patent use codes.** Patents listed for a method of use carry FDA's use code (e.g. U-2360); its meaning
("Management of moderate to severe pain associated with endometriosis") is shown beside it. The meanings come
from FDA's Patent Use Codes table, refreshed weekly, with a stored copy in `backend/data/patent_use_codes.json`.

Companies with no news page in the sheet (checked 18 Dec 2026): Diurnal (part of Neurocrine Biosciences since
2022; its trials were removed), Janssen-Cilag (trials removed), Dong-E-E-Jiao (only Chinese stock-exchange
announcements), Egymedicalpedia (a sponsor name used for Egyptian academic trials, not a company), Gema
Biotech (AMEGA Biotech group; no news page), Immunitor (last releases 2010–2011), Oxolife (no news page; its
news comes through ESHRE and the trade press), PharmEvo (a staff newsletter only), Shandong TheraWisdom (no
English site found), Vitti Labs (publishes through PR Newswire only, which is not read). Their trials are
still updated from the registries every night.

## API endpoints

- `GET /health`
- `GET /api/registries`
- `GET /api/stats`
- `GET /api/sponsors`
- `GET /api/scheduler`
- `GET /api/sync-runs`
- `GET /api/history`
- `GET /api/trials/{registry_id}/history`
- `GET /api/trials?q=&registry=&status=&phase=&industry_only=&limit=&offset=`
- `GET /api/trials/{registry_id}` (includes full raw registry JSON)
- `GET /api/trials/export.csv` (exports all records matching the filters)
- `POST /api/sync/clinicaltrials.gov?limit=1000&start_year=2015`
- `POST /api/sync/ctis?limit=250&start_year=2015`
- `POST /api/sync/eudract?limit=200&start_year=2015`
- `POST /api/sync/europe?limit=1000&start_year=2015` (combined CTIS + EudraCT)

The SQLite database and collected trial data are local to this project folder.

## Europe registry agent

- **CTIS** uses the public CTIS JSON search endpoint (`POST /ctis-public-api/search`) and retrieves complete public dossiers from `/ctis-public-api/retrieve/{EU CT number}`. CTIS records are available under the current EU Clinical Trials Regulation framework from 2022 onward.
- **EudraCT / EU Clinical Trials Register** is the legacy source for Directive-era records. EMA states that it does not provide an external API or bulk data service; the agent therefore uses the public search and trial pages with conservative per-run limits and request pacing. Its HTML extraction is best-effort and may need adjustment if the portal changes.
- The combined Europe agent runs both sources, keeps each registry's original identifier and source URL, and tolerates a single-source failure while recording a warning. The daily GitHub Actions job syncs USA first and Europe second; the local scheduler runs CT.gov at 00:00 IST and Europe at 00:30 IST.
- Europe records appear in the same dashboard and can be filtered by registry. The CTIS/EudraCT agent preserves the source payload/text in `raw` for trial-detail inspection.

China registry agents (ChiCTR and China Drug Trials) remain planned.
