'use client';

import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';
import { trialHref } from '../components/TrialDetail';
import { Metric, TopBar } from '../components/ui';
import { ACTIONS_URL, TRIAL_ID_RE, fmtIST, loadJson, useDataset } from '../lib/data';

type Check = { id: string; group: string; label: string; status: 'ok' | 'warn' | 'fail' | 'info'; value: string | number; detail: string; examples: string[] };
type Run = { registry?: string; warnings?: string[]; trigger_type: string; started_at: string; completed_at: string | null; found: number; new: number | null; updated: number | null; duration_s: number; error: string | null };
type ProbeStep = { name: string; kind: 'reach' | 'parse'; ok: boolean; detail: string; ms: number };
type Agent = {
  key: string; name: string; registry: string; source: string; status: Check['status']; headline: string; notes: string[];
  records: number; previous_found: number | null;
  probe: { status: 'ok' | 'fail'; summary: string; checked_at: string; duration_ms: number; steps: ProbeStep[] } | null;
  last_run: Run | null;
  completeness: Array<{ key: string; label: string; pct: number | null; expected: number; ok: boolean }>;
};
type Health = {
  generated_at: string; overall: 'ok' | 'warn' | 'fail';
  summary: Record<string, number>; counts: { trials: number; unique_trials?: number; history: number; drugs: number; updates: number };
  file_sizes_mb: Record<string, number>; checks: Check[]; runs: Run[]; agents?: Agent[];
};

const STATUS_TEXT = { ok: 'Passed', warn: 'Warning', fail: 'Failed', info: 'Info' } as const;
const STALE_HOURS = 30; // daily schedule + GitHub's occasional delay

function StatusBadge({ status }: { status: Check['status'] }) {
  const icon = status === 'ok' ? '✓' : status === 'warn' ? '!' : status === 'fail' ? '✕' : 'i';
  return <span className={`hbadge ${status}`}><span className="hicon" aria-hidden="true">{icon}</span>{STATUS_TEXT[status]}</span>;
}

export default function HealthPage() {
  const { metadata, loading: metaLoading, error } = useDataset();
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    loadJson<Health>('health').then(setHealth).catch(() => setHealthError('No health report has been published yet. It is created on the next sync.'));
    const t = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(t);
  }, []);

  // Freshness is computed in the browser, so a sync that never ran still shows up here.
  const lastOk = health?.runs.find(r => !r.error && r.completed_at)?.completed_at || metadata?.last_sync?.completed_at || null;
  const ageHours = lastOk ? (now - new Date(lastOk).getTime()) / 3_600_000 : null;
  const freshness: Check = {
    id: 'freshness', group: 'Sync', label: `Data refreshed within the last ${STALE_HOURS} hours`,
    status: ageHours === null ? 'fail' : ageHours > 72 ? 'fail' : ageHours > STALE_HOURS ? 'warn' : 'ok',
    value: ageHours === null ? 'Never' : ageHours < 1 ? `${Math.round(ageHours * 60)} min ago` : `${Math.round(ageHours)} h ago`,
    detail: ageHours !== null && ageHours > STALE_HOURS
      ? 'The nightly sync has not completed recently. Open the run log to check whether the scheduled workflow is failing or was disabled (GitHub pauses schedules after 60 days without repository activity).'
      : 'Data is refreshed every night at about midnight India time.',
    examples: [],
  };
  const checks = useMemo(() => (health ? [freshness, ...health.checks] : [freshness]), [health, freshness.status, freshness.value]);
  const overall = checks.some(c => c.status === 'fail') ? 'fail' : checks.some(c => c.status === 'warn') ? 'warn' : 'ok';
  const groups = [...new Set(checks.map(c => c.group))];
  const loading = metaLoading || (!health && !healthError);

  return <>
    <TopBar active="health" lastSync={metadata?.last_sync?.completed_at} loading={metaLoading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Data health</h2>
        <p style={{ margin: '0 0 6px' }}><Link href="/api-access/">API &amp; MCP access →</Link> read the same data from your own tools.</p>
        <p>Automatic checks on the trial database, run after every nightly sync: is the data fresh, complete, inside the Stage 1 scope, and within storage limits?</p>
      </div>

      {loading ? <div className="card empty">Loading health report…</div> : <>
        <section className={`card health-banner ${overall}`}>
          <div className="hb-icon" aria-hidden="true">{overall === 'ok' ? '✓' : overall === 'warn' ? '!' : '✕'}</div>
          <div style={{ flex: 1 }}>
            <h3>{overall === 'ok' ? 'All systems healthy' : overall === 'warn' ? 'Healthy, with warnings to review' : 'Problem detected'}</h3>
            <p>{checks.filter(c => c.status === 'fail').length} failed · {checks.filter(c => c.status === 'warn').length} warnings · {checks.filter(c => c.status === 'ok').length} passed{health && <> · report generated {fmtIST(health.generated_at)} IST</>}</p>
          </div>
          {ACTIONS_URL && <a className="btn" href={ACTIONS_URL} target="_blank" rel="noreferrer" style={{ textDecoration: 'none', color: 'var(--text)' }}>Open run log</a>}
        </section>
        {healthError && <div className="card note" style={{ marginTop: 12 }}>{healthError}</div>}

        <section className="metrics">
          <Metric label="Last successful sync" value={freshness.value as string} sub={lastOk ? `${fmtIST(lastOk)} IST` : 'No sync yet'} />
          <Metric label="Unique trials" value={(health?.counts.unique_trials ?? metadata?.unique_trial_count ?? health?.counts.trials ?? 0).toLocaleString('en-IN')} sub={`${(health?.counts.trials ?? metadata?.trial_count ?? 0).toLocaleString('en-IN')} registry records`} />
          <Metric label="History records" value={(health?.counts.history ?? metadata?.history_count ?? 0).toLocaleString('en-IN')} sub={`${health?.counts.updates ?? 0} detected changes`} />
          <Metric label="Drug profiles" value={String(health?.counts.drugs ?? metadata?.drug_count ?? 0)} sub="Built from trial interventions" />
        </section>

        {health?.agents && health.agents.length > 0 && <section style={{ marginBottom: 16 }}>
          <div className="section-head" style={{ margin: '4px 0 10px' }}><h3 style={{ margin: 0, fontSize: 16 }}>Agent health</h3><span className="t-meta">Each agent is tested live before every sync. <Link href="/agents/">Open the Agents page</Link> for what each one examined, kept and left out, and its run history.</span></div>
          <div className="agent-grid">{health.agents.map(a => <AgentCard key={a.key} agent={a} />)}</div>
        </section>}

        {groups.filter(g => g !== 'Agents').map(group => <section className="card" key={group} style={{ marginBottom: 16 }}>
          <div className="group-head">{group}</div>
          {checks.filter(c => c.group === group).map(c => <div key={c.id} className={`hrow ${open === c.id ? 'open' : ''}`}>
            <button className="hrow-main" onClick={() => setOpen(open === c.id ? null : c.id)} aria-expanded={open === c.id}>
              <StatusBadge status={c.status} />
              <span className="hlabel">{c.label}</span>
              <span className="hvalue">{String(c.value)}</span>
              <span className="chev" aria-hidden="true">{open === c.id ? '−' : '+'}</span>
            </button>
            {open === c.id && <div className="hrow-detail">
              <p>{c.detail}</p>
              {c.examples.length > 0 && <div className="chips">{c.examples.map(x => TRIAL_ID_RE.test(x) ? <Link key={x} className="chip mono" href={trialHref(x)}>{x}</Link> : <span key={x} className="chip">{x}</span>)}{c.examples.length >= 25 && <span className="t-meta">first 25 shown</span>}</div>}
            </div>}
          </div>)}
        </section>)}

        {health && <div className="grid2">
          <section className="card">
            <div className="group-head">Sync runs</div>
            <div style={{ overflowX: 'auto' }}><table className="mini">
              <thead><tr><th>Finished (IST)</th><th>Registry</th><th>Trigger</th><th className="num">Trials</th><th className="num">New</th><th className="num">Changed</th><th className="num">Time</th><th>Result</th></tr></thead>
              <tbody>
                {health.runs.map((r, i) => <tr key={i}>
                  <td className="nowrap">{fmtIST(r.completed_at || r.started_at)}</td>
                  <td>{(r.registry || 'ClinicalTrials.gov').replace('Europe (CTIS + EudraCT)', 'CTIS + EudraCT')}</td>
                  <td>{r.trigger_type === 'workflow_dispatch' ? 'Manual' : r.trigger_type === 'push' ? 'Code push' : r.trigger_type === 'schedule' || r.trigger_type === 'scheduled' ? 'Nightly' : r.trigger_type}</td>
                  <td className="num">{r.error ? '—' : r.found}</td><td className="num">{r.new ?? '—'}</td><td className="num">{r.updated ?? '—'}</td>
                  <td className="num">{r.duration_s ? `${Math.round(r.duration_s)}s` : '—'}</td>
                  <td>{r.error ? <span className="hbadge fail" title={r.error}><span className="hicon">✕</span>Failed</span> : r.warnings?.length ? <span className="hbadge warn" title={r.warnings.join(' | ')}><span className="hicon">!</span>Partial</span> : <span className="hbadge ok"><span className="hicon">✓</span>OK</span>}</td>
                </tr>)}
                {!health.runs.length && <tr><td colSpan={8} className="t-meta">The run log starts with the next sync.</td></tr>}
              </tbody>
            </table></div>
            {health.runs.find(r => r.error) && <p className="t-meta" style={{ padding: '0 12px 12px' }}>Latest error: {health.runs.find(r => r.error)!.error}</p>}
          </section>
          <section className="card">
            <div className="group-head">Data files</div>
            <table className="mini">
              <thead><tr><th>File</th><th className="num">Size</th><th>Of 100 MB limit</th></tr></thead>
              <tbody>{Object.entries(health.file_sizes_mb).sort((a, b) => b[1] - a[1]).map(([f, mb]) => <tr key={f}>
                <td className="mono">{f}</td><td className="num">{mb < 0.1 ? '<0.1' : mb} MB</td>
                <td><div className="meter" title={`${mb} MB of 100 MB`}><div style={{ width: `${Math.min(100, mb)}%` }} /></div></td>
              </tr>)}</tbody>
            </table>
          </section>
        </div>}
      </>}
      <footer className="footer">Checks run in GitHub Actions after each sync and are published with the data. Freshness is checked live in your browser.</footer>
    </main>
  </>;
}

function AgentCard({ agent }: { agent: Agent }) {
  const run = agent.last_run;
  return <article className={`card agent-card ${agent.status}`}>
    <header className="agent-head">
      <div><div className="agent-name">{agent.name}</div><div className="t-meta">{agent.source}</div></div>
      <StatusBadge status={agent.status} />
    </header>
    <div className="agent-headline">{agent.headline}</div>
    <div className="agent-stats">
      <div><div className="k">Trials stored</div><div className="v">{agent.records.toLocaleString('en-IN')}</div></div>
      <div><div className="k">Last run</div><div className="v">{run ? (run.error ? 'Failed' : `${run.found} found`) : '—'}</div></div>
      <div><div className="k">Run time</div><div className="v">{run?.duration_s ? `${Math.round(run.duration_s)}s` : '—'}</div></div>
    </div>

    <div className="agent-sub">Live probe {agent.probe && <span className="t-meta">· {fmtIST(agent.probe.checked_at)} IST · {Math.round(agent.probe.duration_ms / 100) / 10}s</span>}</div>
    {agent.probe ? <ul className="probe-steps">{agent.probe.steps.map((st, i) => <li key={i} className={st.ok ? 'ok' : 'fail'}>
      <span className="hicon" aria-hidden="true">{st.ok ? '✓' : '✕'}</span>
      <div><div className="step-name">{st.name} <span className="t-meta">{st.ms} ms</span></div><div className="step-detail">{st.detail}</div></div>
    </li>)}</ul> : <div className="note">No probe result yet. It runs at the start of the next sync.</div>}

    <div className="agent-sub">Data quality <span className="t-meta">· share of this agent&apos;s trials with each field</span></div>
    <div className="quality">{agent.completeness.map(c => <div key={c.key} className={`q-row ${c.ok ? '' : 'low'}`} title={c.pct === null ? 'No trials yet' : `${c.pct}% (expected at least ${c.expected}%)`}>
      <span className="q-label">{c.label}</span>
      <span className="q-track"><span className="q-fill" style={{ width: `${c.pct ?? 0}%` }} /><span className="q-mark" style={{ left: `${c.expected}%` }} /></span>
      <span className="q-pct">{c.pct === null ? '—' : `${c.pct}%`}</span>
    </div>)}</div>

    {agent.notes.length > 0 && <ul className="agent-notes">{agent.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
  </article>;
}
