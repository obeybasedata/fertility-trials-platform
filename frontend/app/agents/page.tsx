'use client';

import { useEffect, useMemo, useState } from 'react';
import { Metric, TopBar } from '../components/ui';
import { ACTIONS_URL, fmtIST, loadJson, useDataset, useNews, usePersistentState } from '../lib/data';
import type { NewsData } from '../lib/data';
import { SYNC_EXTRA, runAgents, useManualSync } from '../lib/sync';

type Sync = ReturnType<typeof useManualSync>;

type Screening = { examined: number; kept: number; rejected: Record<string, number>; examples?: Record<string, Array<[string, string, string]>> };
type Run = {
  unavailable?: string;
  registry: string; trigger_type: string; started_at: string; completed_at: string | null; batch?: string;
  found: number; saved?: number; new: number | null; updated: number | null; unchanged?: number; removed?: number;
  duration_s: number; search_s?: number; error: string | null; warnings?: string[]; screening?: Screening;
};
type ProbeStep = { name: string; kind: 'reach' | 'parse'; ok: boolean; detail: string; ms: number };
type Agent = {
  key: string; name: string; registry: string; source: string; status: 'ok' | 'warn' | 'fail' | 'info' | 'blocked'; headline: string; notes: string[];
  records: number; previous_found: number | null;
  probe: { status: 'ok' | 'fail' | 'blocked'; summary: string; checked_at: string; duration_ms: number; steps: ProbeStep[] } | null;
  last_run: Run | null;
  completeness: Array<{ key: string; label: string; pct: number | null; expected: number; ok: boolean }>;
};
type Health = { generated_at: string; runs: Run[]; agents?: Agent[] };

const REASONS: Record<string, string> = {
  not_fertility: 'Not about fertility',
  no_drug_type: 'No drug or biological intervention',
  no_real_drug: 'Drug entry is a procedure, lab method or "no intervention"',
  excluded: 'Excluded by hand',
};
const REASON_SHADE: Record<string, string> = { not_fertility: 'r1', no_drug_type: 'r2', no_real_drug: 'r3', excluded: 'r4' };
const URLS: Record<string, string> = {
  'ClinicalTrials.gov': 'https://clinicaltrials.gov/study/{id}',
  CTIS: 'https://euclinicaltrials.eu/ctis-public/view/{id}',
  EudraCT: 'https://www.clinicaltrialsregister.eu/ctr-search/search?query={id}',
  ISRCTN: 'https://www.isrctn.com/{id}',
  ANZCTR: 'https://www.anzctr.org.au/{id}.aspx',
  IRCT: 'https://en.irct.ir/search/result?query={id}',
};
const STATUS_TEXT = { ok: 'Working', warn: 'Needs attention', fail: 'Not working', info: 'Not run yet', blocked: 'No automatic access' } as const;
const secs = (s?: number | null) => (s == null ? '—' : s >= 90 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
const num = (n?: number | null) => (n == null ? '—' : n.toLocaleString('en-IN'));

function nextRun(): Date {
  // The workflow runs daily at 18:30 UTC (12:00 AM IST).
  const now = new Date(); const n = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 18, 30));
  if (n <= now) n.setUTCDate(n.getUTCDate() + 1);
  return n;
}

export default function AgentsPage() {
  const { metadata, loading, error } = useDataset();
  const [health, setHealth] = useState<Health | null>(null);
  const [failed, setFailed] = useState('');
  const [agentFilter, setAgentFilter] = usePersistentState('agents.filter', '');
  useEffect(() => { loadJson<Health>('health').then(setHealth).catch(e => setFailed(String(e))); }, []);
  const agents = health?.agents || [];
  const runs = useMemo(() => (health?.runs || []).filter(r => r.registry), [health]);
  const lastBatch = runs[0]?.batch;
  const batchRuns = runs.filter(r => r.batch && r.batch === lastBatch);
  const totalTime = batchRuns.reduce((a, r) => a + (r.duration_s || 0), 0);
  const collecting = agents.filter(a => a.status !== 'blocked');
  const working = collecting.filter(a => a.status === 'ok').length;
  const sync = useManualSync();

  return <>
    <TopBar active="agents" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Agents</h2>
        <p>Registry agents collect trials every night, one per registry (US, EU, UK, Australia/NZ and Iran; China, India and Japan are checked but give no automatic access), and a news agent reads the sponsors’ press and investor pages. This page shows what each one did on its last run, why it kept or left out each trial it looked at, and how it has performed night after night.</p>
      </div>
      {failed && <div className="card note">Agent data could not be loaded: {failed}</div>}

      <section className="metrics">
        <Metric label="Last run" value={runs[0] ? fmtIST(runs[0].completed_at || runs[0].started_at).split(',').slice(0, 1).join('') : '—'} sub={runs[0] ? `${fmtIST(runs[0].completed_at || runs[0].started_at).split(',').pop()?.trim()} IST · ${runs[0].trigger_type === 'schedule' ? 'scheduled' : runs[0].trigger_type}` : 'No run yet'} />
        <Metric label="Run time" value={batchRuns.length ? secs(totalTime) : '—'} sub="All registry agents, one after another" />
        <Metric label="Agents working" value={collecting.length ? `${working} of ${collecting.length}` : '—'} sub={collecting.length && working < collecting.length ? 'See the cards below' : agents.length > collecting.length ? `${agents.length - collecting.length} registries give no automatic access` : 'Live checks and last run passed'} />
        <Metric label="Next run" value={fmtIST(nextRun().toISOString()).split(',')[0]} sub={`12:00 AM IST daily${ACTIONS_URL ? ' · or start one from GitHub Actions' : ''}`} />
      </section>

      <ManualSyncCard sync={sync} />

      <section className="card pad pipeline">
        {[
          ['Search', 'Queries the registry with the Stage 1 keywords plus fertility-treatment terms, trials from 2015 on.'],
          ['Read', 'Reads each record in full: title, conditions, summary, inclusion criteria, arms, outcomes.'],
          ['Screen', 'Keeps trials about fertility that give a real drug; leaves out procedures, lab methods and off-topic trials.'],
          ['Compare', 'Compares each kept trial with last night’s version and logs real changes.'],
          ['Publish', 'Combines registrations of the same trial, rebuilds drug profiles and updates this site.'],
        ].map(([t, d], i) => <div key={t} className="pipe-step"><span className="pipe-n">{i + 1}</span><div><strong>{t}</strong><p>{d}</p></div></div>)}
      </section>

      {!health && !failed && <div className="card empty">Loading agent data…</div>}
      {agents.map(a => <AgentPanel key={a.key} agent={a} runs={runs.filter(r => r.registry === a.registry)} sync={sync} />)}
      <NewsAgentPanel sync={sync} />

      {runs.length > 0 && <section className="card" style={{ marginTop: 16 }}>
        <div className="toolbar">
          <strong style={{ marginRight: 8 }}>Run log</strong>
          <select className="field" value={agentFilter} onChange={e => setAgentFilter(e.target.value)} aria-label="Agent">
            <option value="">All agents</option>{agents.map(a => <option key={a.key} value={a.registry}>{a.name}</option>)}
          </select>
          <span className="t-meta">Last {runs.length} runs kept</span>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table className="table runlog">
            <thead><tr><th>Finished (IST)</th><th>Agent</th><th>Result</th><th className="num">Run time</th><th className="num">Examined</th><th className="num">Kept</th><th className="num">New</th><th className="num">Changed</th><th className="num">Removed by rules</th></tr></thead>
            <tbody>{runs.filter(r => !agentFilter || r.registry === agentFilter).map((r, i) => <tr key={i} className="static">
              <td className="nowrap">{fmtIST(r.completed_at || r.started_at)}</td>
              <td>{r.registry}</td>
              <td>{r.unavailable && !r.error ? <span className="hbadge blocked"><span className="hicon">–</span>{/^Offline/.test(r.unavailable) ? 'Offline' : 'No access'}</span> : r.error ? <span className="hbadge fail"><span className="hicon">✕</span>Failed</span> : r.warnings?.length ? <span className="hbadge warn"><span className="hicon">!</span>Partial</span> : <span className="hbadge ok"><span className="hicon">✓</span>OK</span>}
                {r.error && <div className="t-meta" style={{ maxWidth: 360 }}>{r.error}</div>}</td>
              <td className="num">{secs(r.duration_s)}</td>
              <td className="num">{num(r.screening?.examined)}</td>
              <td className="num"><strong>{num(r.found)}</strong></td>
              <td className="num">{num(r.new)}</td>
              <td className="num" title={r.screening ? '' : 'Older runs counted every refreshed record here, not only real changes'}>{r.screening ? num(r.updated) : '—'}</td>
              <td className="num">{num(r.removed)}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </section>}
      <footer className="footer">Agents run in GitHub Actions. “Examined” counts every trial an agent read; runs from before this page existed show no screening or change numbers. “Changed” counts only real edits by the sponsor.</footer>
    </main>
  </>;
}

function BlockedPanel({ agent, sync }: { agent: Agent; sync: Sync }) {
  const check = agent.probe?.steps?.[0];
  return <section className="card agent-panel blocked">
    <header className="ap-head">
      <div>
        <div className="ap-name">{agent.name}</div>
        <div className="t-meta">{agent.source}</div>
      </div>
      <div className="ap-actions"><SyncButton sync={sync} target={agent.key} label={agent.name} blocked /><span className="hbadge blocked"><span className="hicon">–</span>{agent.headline || STATUS_TEXT.blocked}</span></div>
    </header>
    <p style={{ margin: '4px 0 8px' }}>{agent.notes[0]}</p>
    <div className="t-meta">The tracker does not work around firewalls or captchas. {check ? `Tonight's check: the site answered ${check.ok ? check.detail : 'no response'}.` : 'The site is checked every night.'}
      {agent.records > 0 && ` ${agent.records} trials collected earlier are still shown.`}</div>
  </section>;
}

function AgentPanel({ agent, runs, sync }: { agent: Agent; runs: Run[]; sync: Sync }) {
  if (agent.status === 'blocked') return <BlockedPanel agent={agent} sync={sync} />;
  const run = agent.last_run;
  const sc = run?.screening;
  const [showExamples, setShowExamples] = useState(false);
  const rejected = sc ? Object.entries(sc.rejected) : [];
  const total = sc ? Math.max(1, sc.examined) : 1;
  const history = [...runs].reverse().slice(-40);
  const maxKept = Math.max(1, ...history.map(r => r.found || 0));
  return <section className={`card agent-panel ${agent.status}`}>
    <header className="ap-head">
      <div>
        <div className="ap-name">{agent.name}</div>
        <div className="t-meta">{agent.source}</div>
      </div>
      <div className="ap-actions"><SyncButton sync={sync} target={agent.key} label={agent.name} /><span className={`hbadge ${agent.status}`}><span className="hicon">{agent.status === 'ok' ? '✓' : agent.status === 'fail' ? '✕' : '!'}</span>{STATUS_TEXT[agent.status]}</span></div>
    </header>

    <div className="ap-grid">
      <div>
        <div className="agent-sub" style={{ marginTop: 0 }}>Last run</div>
        {run ? <dl className="dl ap-dl">
          <div><dt>Finished</dt><dd>{fmtIST(run.completed_at || run.started_at)} IST</dd></div>
          <div><dt>Run time</dt><dd>{secs(run.duration_s)}{run.search_s != null && <span className="t-meta"> · search &amp; read {secs(run.search_s)}</span>}</dd></div>
          <div><dt>Trials kept</dt><dd>{num(run.found)} <span className="t-meta">({num(agent.records)} stored for this registry)</span></dd></div>
          <div><dt>New · changed · unchanged</dt><dd>{num(run.new)} · {num(run.updated)} · {num(run.unchanged)}</dd></div>
          <div><dt>Removed by the current rules</dt><dd>{num(run.removed)}</dd></div>
          {run.error && <div><dt>Error</dt><dd className="danger-text">{run.error}</dd></div>}
          {run.warnings && run.warnings.length > 0 && <div><dt>Source problems</dt><dd>{run.warnings.slice(0, 3).join(' · ')}</dd></div>}
        </dl> : <div className="note">This agent has not run yet.</div>}
      </div>

      <div>
        <div className="agent-sub" style={{ marginTop: 0 }}>What it looked at</div>
        {sc ? <>
          <div className="funnel-total"><strong>{num(sc.examined)}</strong> trials read · <strong>{num(sc.kept)}</strong> kept ({Math.round((sc.kept / total) * 100)}%)</div>
          <div className="funnel-bar" role="img" aria-label={`Kept ${sc.kept}; ${rejected.map(([k, v]) => `${REASONS[k] || k} ${v}`).join('; ')}`}>
            <span className="fb kept" style={{ flexGrow: sc.kept }} title={`Kept: ${sc.kept}`} />
            {rejected.map(([k, v]) => <span key={k} className={`fb ${REASON_SHADE[k] || 'r4'}`} style={{ flexGrow: v }} title={`${REASONS[k] || k}: ${v}`} />)}
          </div>
          <ul className="funnel-legend">
            <li><i className="fb kept" />Kept<b>{num(sc.kept)}</b></li>
            {rejected.map(([k, v]) => <li key={k}><i className={`fb ${REASON_SHADE[k] || 'r4'}`} />{REASONS[k] || k}<b>{num(v)}</b></li>)}
          </ul>
          {sc.examples && Object.keys(sc.examples).length > 0 && <button className="linklike" onClick={() => setShowExamples(v => !v)}>{showExamples ? 'Hide examples' : 'Show examples of trials left out'}</button>}
          {showExamples && sc.examples && <div className="examples">
            {Object.entries(sc.examples).map(([k, list]) => <div key={k}>
              <div className="ex-reason">{REASONS[k] || k}</div>
              <ul>{list.map(([id, title, why]) => <li key={id}>
                <a href={(URLS[agent.registry] || '').replace('{id}', id)} target="_blank" rel="noreferrer" className="mono">{id}</a> {title}
                {why && <div className="t-meta">{why}</div>}
              </li>)}</ul>
            </div>)}
          </div>}
        </> : <div className="note">Screening numbers appear after the next nightly run.</div>}
      </div>

      <div>
        <div className="agent-sub" style={{ marginTop: 0 }}>Live check before the run {agent.probe && <span className="t-meta">· {Math.round(agent.probe.duration_ms / 100) / 10}s</span>}</div>
        {agent.probe ? <ul className="probe-steps">{agent.probe.steps.map((st, i) => <li key={i} className={st.ok ? 'ok' : 'fail'}>
          <span className="hicon" aria-hidden="true">{st.ok ? '✓' : '✕'}</span>
          <div><div className="step-name">{st.name} <span className="t-meta">{st.ms} ms</span></div><div className="step-detail">{st.detail}</div></div>
        </li>)}</ul> : <div className="note">No live check yet.</div>}
        <div className="agent-sub">Data quality</div>
        <div className="quality">{agent.completeness.map(c => <div key={c.key} className={`q-row ${c.ok ? '' : 'low'}`} title={c.pct === null ? 'No trials yet' : `${c.pct}% (expected at least ${c.expected}%)`}>
          <span className="q-label">{c.label}</span>
          <span className="q-track"><span className="q-fill" style={{ width: `${c.pct ?? 0}%` }} /><span className="q-mark" style={{ left: `${c.expected}%` }} /></span>
          <span className="q-pct">{c.pct === null ? '—' : `${c.pct}%`}</span>
        </div>)}</div>
      </div>
    </div>

    {agent.notes.length > 0 && <ul className="agent-notes">{agent.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}

    {history.length > 1 && <div className="ap-history">
      <div className="agent-sub">Trials kept per run <span className="t-meta">· last {history.length} runs, oldest on the left</span></div>
      <div className="minibars">
        {history.map((r, i) => <div key={i} className={`mb ${r.error ? 'failed' : ''}`} title={`${fmtIST(r.completed_at || r.started_at)} IST\n${r.error ? 'Failed: ' + r.error : `${r.found} kept · ${r.new ?? 0} new · ${r.updated ?? 0} changed · ${secs(r.duration_s)}`}`}>
          <span style={{ height: r.error ? '100%' : `${Math.max(4, ((r.found || 0) / maxKept) * 100)}%` }}>{r.error ? '✕' : ''}</span>
        </div>)}
      </div>
      <div className="mb-axis"><span>{history[0] && fmtIST(history[0].started_at).split(',')[0]}</span><span>max {num(maxKept)}</span><span>{fmtIST(history[history.length - 1].started_at).split(',')[0]}</span></div>
    </div>}
  </section>;
}

const NEWS_STATUS: Record<string, [string, string]> = {
  ok: ['ok', 'Read'], 'no articles': ['warn', 'Opened, no articles found'], blocked: ['fail', 'Site blocks automated readers'],
  unreachable: ['fail', 'Site not reachable'], failed: ['fail', 'Could not open'], 'no news page': ['info', 'No news page in the sheet'], pending: ['info', 'New pages: read on the next run'],
};
const METHOD_TEXT: Record<string, string> = { page: 'article list', feed: 'news feed', 'linked page': 'linked news list', 'page code': 'links in page code', sitemap: 'site map', 'rendered page': 'page opened in a browser', 'slide decks': 'slide decks and reports' };

function NewsAgentPanel({ sync }: { sync: Sync }) {
  const news = useNews();
  const [show, setShow] = usePersistentState<'problems' | 'all'>('agents.news.show', 'problems');
  if (!news) return <section className="card agent-panel info"><div className="ap-head"><div><h3>News agent</h3>
    <p className="t-meta">Reads the press-release and investor pages of the companies in the industry sheet and keeps the articles about our trials and drugs. {news === undefined ? 'Loading its last run…' : 'Results appear after its first run.'}</p></div></div></section>;
  const r = news.run;
  const withPages = news.companies.filter(c => c.status !== 'no news page');
  const level = r.failed > withPages.length / 2 ? 'fail' : r.failed || withPages.some(c => c.status === 'no articles') ? 'warn' : 'ok';
  const rows = (show === 'all' ? news.companies : news.companies.filter(c => c.status !== 'ok' || c.via === 'alternative')) as NewsData['companies'];
  return <section className={`card agent-panel ${level}`}>
    <div className="ap-head"><div>
      <h3>News agent <span className="t-meta">· company press &amp; investor pages</span></h3>
      <p className="t-meta" style={{ margin: '4px 0 0' }}>{r.fetched ? <>Sites read {fmtIST(r.completed_at)} IST · {secs(r.duration_s)}</>
        : <>Sites last read {r.sites_read_at ? `${fmtIST(r.sites_read_at)} IST` : 'at the last nightly run'} · saved news re-checked against new data {fmtIST(r.completed_at)} IST</>}</p>
    </div><div className="ap-actions"><SyncButton sync={sync} target="news" label="News agent" /></div></div>
    <section className="metrics" style={{ margin: '14px 0' }}>
      <Metric label="Companies read" value={`${r.ok} of ${r.with_pages}`} sub={`${r.companies - r.with_pages} companies have no news page in the sheet`} />
      <Metric label="Articles listed" value={num(r.listed)} sub={`${num(r.read)} new ones read this run`} />
      <Metric label="Matched to our data" value={num(r.items)} sub={`${num(r.new_matches)} new this run`} />
      <Metric label="Investor decks" value={num(r.decks ?? 0)} sub={`${num(r.deck_facts ?? 0)} slide lines kept · ${num(r.decks_read ?? 0)} read this run`} />
      <Metric label="Upcoming dates" value={num(news.items.reduce((a, i) => a + i.upcoming.filter(u => !u.past).length, 0) + news.registry_upcoming.length)} sub={`${num(news.registry_upcoming.length)} from registry estimates`} />
    </section>
    <div className="toolbar" style={{ padding: 0, border: 0 }}>
      <strong style={{ marginRight: 8 }}>Companies</strong>
      <div className="segmented">{(['problems', 'all'] as const).map(k => <button key={k} className={show === k ? 'on' : ''} onClick={() => setShow(k)}>{k === 'all' ? `All (${news.companies.length})` : `Needs a look (${news.companies.filter(c => c.status !== 'ok' || c.via === 'alternative').length})`}</button>)}</div>
    </div>
    <div style={{ overflowX: 'auto' }}><table className="table runlog">
      <thead><tr><th>Company</th><th>Result</th><th>Pages</th><th className="num">Listed</th><th className="num">Read</th><th className="num">Matched</th><th className="num">Decks</th></tr></thead>
      <tbody>{rows.map(c => { const [cls, label] = c.status === 'ok' && c.via === 'alternative' ? ['ok', 'Read from another source'] : NEWS_STATUS[c.status] || ['info', c.status]; return <tr key={c.company} className="static">
        <td>{c.company}{c.note && <div className="t-meta">Note: {c.note}</div>}</td>
        <td><span className={`hbadge ${cls}`}><span className="hicon">{cls === 'ok' ? '✓' : cls === 'fail' ? '✕' : '!'}</span>{label}</span></td>
        <td>{c.pages.map((p, i) => <div key={i} className="t-meta"><a href={p.url} target="_blank" rel="noreferrer">{p.alternative ? (/prnewswire|globenewswire/.test(p.url) ? 'Newswire page' : 'Other company page') : p.kind === 'investor' ? 'Investor page' : 'Press page'}</a>{p.method && p.found ? ` · ${p.found} via ${METHOD_TEXT[p.method] || p.method}` : ''}{p.error && <span className="news-err"> · {p.error}</span>}{p.note && <span> · {p.note}</span>}</div>)}</td>
        <td className="num">{num(c.listed)}</td><td className="num">{num(c.read)}{c.unread ? <div className="t-meta">+{c.unread} next run</div> : c.listed && !c.read ? <div className="t-meta">all read before</div> : null}</td><td className="num">{num(c.matched)}</td>
        <td className="num">{c.decks ? <>{num(c.decks.found)}{c.decks.read ? <div className="t-meta">{c.decks.read} read · {c.decks.facts} lines</div> : null}{c.decks.error || c.decks.skipped?.length ? <div className="t-meta news-err">{c.decks.error || c.decks.skipped!.map(x => x.why).join('; ')}</div> : null}</> : '–'}</td>
      </tr>; })}</tbody>
    </table></div>
    {rows.length === 0 && <div className="note">Every company page was read on the last run.</div>}
    <ul className="agent-notes">
      <li>An article is kept only when it names one of our trials (NCT, EudraCT or CTIS number, or the trial’s acronym in the sponsor’s own news) or one of our drugs (name, brand or research code) in a fertility context. The company profile at the end of a press release is ignored, so a release is not tagged with every product the company sells.</li>
      <li>For each page the agent tries, in order: the article list on the page, the site’s news feed, a “Press releases” or “News” link on the page, article links written into the page’s code, and the site map. When none of these works but the page opened normally, the list is drawn by JavaScript: the agent then opens the page in a headless browser, as a person’s browser would, and reads the list it shows (“rendered page”). Pages that refuse automated visits are never opened this way. “Opened, no articles found” means even that found nothing.</li>
      <li>“Read 0 · all read before” is not an error: every article on the list was already read on an earlier night, so there was nothing new to open.</li>
      <li>Investor presentations: on each investor page (and the “Presentations” page it links to) the agent finds the PDF slide decks, reads the newest three it has not read yet (decks from the last two years, up to 40 MB), and keeps the lines that name one of our drugs or trials together with a phase, a milestone or a date. Each line shows its slide number and links to the deck. Slides that are only pictures have no text to read; their number is shown on the deck.</li>
      <li>When a company’s own site blocks automated visits (HTTP 403) or cannot be reached, the agent does not try to get around it. It reads the same press releases where the company also publishes them: pages named in <code>alt_sources</code> in <code>company_sources.json</code>, then the company’s PR Newswire and GlobeNewswire pages. Such companies show “Read from another source”.</li>
    </ul>
  </section>;
}


const RUN_STATE: Record<string, string> = { queued: 'Waiting to start', waiting: 'Waiting to start', pending: 'Waiting to start', requested: 'Waiting to start', in_progress: 'Running' };

/** "Sync now" for one agent; shown only to editors. */
function SyncButton({ sync, target, label, blocked = false }: { sync: Sync; target: string; label: string; blocked?: boolean }) {
  if (!sync.canSync || sync.notSetUp) return null;
  const run = sync.runFor(target);
  if (run) return <a className="sync-state" href={run.url} target="_blank" rel="noreferrer">{RUN_STATE[run.status] || 'Running'}…</a>;
  return <button className="btn sm" disabled={sync.starting !== null} onClick={() => sync.start([target], label)}>{sync.starting === target ? 'Starting…' : blocked ? 'Check now' : 'Sync now'}</button>;
}

function ManualSyncCard({ sync }: { sync: Sync }) {
  const [loadedAt] = useState(() => Date.now());
  const finishedSince = sync.runs.find(r => r.status === 'completed' && new Date(r.updated_at).getTime() > loadedAt);
  const title = (t: string) => t?.startsWith('Manual sync: ') ? `Manual: ${runAgents({ title: t } as never).map(k => k === 'all' ? 'everything' : k).join(', ')}` : t;
  return <section className="card pad manual-sync">
    <div className="ms-head">
      <div>
        <strong>Manual sync</strong>
        <p className="t-meta" style={{ margin: '2px 0 0' }}>Every agent runs on its own at 12:00 AM IST. Editors can also start a sync now, for everything or for one agent; the site updates itself when it finishes (usually 5–25 minutes).</p>
      </div>
      {sync.canSync && !sync.notSetUp && <div className="ms-buttons">
        <button className="btn primary" disabled={sync.starting !== null || Boolean(sync.runFor('all'))} onClick={() => sync.start(['all'], 'Everything')}>{sync.starting === 'all' ? 'Starting…' : 'Sync everything now'}</button>
        {SYNC_EXTRA.map(x => { const run = sync.runFor(x.key); return run
          ? <a key={x.key} className="sync-state" href={run.url} target="_blank" rel="noreferrer">{x.label}: {RUN_STATE[run.status] || 'Running'}…</a>
          : <button key={x.key} className="btn" title={x.detail} disabled={sync.starting !== null} onClick={() => sync.start([x.key], x.label)}>{sync.starting === x.key ? 'Starting…' : `Sync ${x.label.charAt(0).toLowerCase() === 'p' ? x.label : x.label.toLowerCase()}`}</button>; })}
      </div>}
    </div>
    {!sync.configured ? <p className="t-meta">Sign-in is not set up on this site, so syncs can be started only from GitHub Actions.</p>
      : !sync.signedIn ? <p className="t-meta">Sign in as an editor to start a sync by hand.</p>
        : !sync.canSync ? <p className="t-meta">Your account can follow trials but cannot start syncs. An administrator can add you as an editor.</p>
          : sync.notSetUp ? <p className="note">Manual sync is not switched on yet: {sync.error} (one-time setup, see README “Manual sync”).</p> : null}
    {sync.message && <p className="ms-msg">{sync.message}</p>}
    {sync.error && !sync.notSetUp && <p className="ms-err">{sync.error}</p>}
    {finishedSince && <p className="ms-msg">A sync finished at {fmtIST(finishedSince.updated_at)} IST{finishedSince.conclusion !== 'success' ? ' with problems' : ''}. <button className="linklike" onClick={() => location.reload()}>Reload to see the new data</button> (the site can take a minute more to update).</p>}
    {sync.canSync && sync.runs.length > 0 && <div style={{ overflowX: 'auto' }}><table className="table runlog">
      <thead><tr><th>Started (IST)</th><th>What</th><th>Started by</th><th>Status</th><th></th></tr></thead>
      <tbody>{sync.runs.slice(0, 6).map(r => <tr key={r.id} className="static">
        <td className="nowrap">{fmtIST(r.created_at)}</td>
        <td>{r.event === 'schedule' ? 'Nightly sync (everything)' : title(r.title)}</td>
        <td>{sync.who(r)}</td>
        <td>{r.status !== 'completed' ? <span className="hbadge info"><span className="hicon">…</span>{RUN_STATE[r.status] || 'Running'}</span>
          : r.conclusion === 'success' ? <span className="hbadge ok"><span className="hicon">✓</span>Finished</span>
            : <span className="hbadge fail"><span className="hicon">✕</span>{r.conclusion === 'cancelled' ? 'Cancelled' : 'Failed'}</span>}</td>
        <td><a href={r.url} target="_blank" rel="noreferrer">Details ↗</a></td>
      </tr>)}</tbody>
    </table></div>}
  </section>;
}
