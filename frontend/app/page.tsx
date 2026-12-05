'use client';

import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH || '';
const ACTIONS_URL = process.env.NEXT_PUBLIC_GITHUB_ACTIONS_URL || '';
const PAGE_SIZE = 25;

/* ---------- Types ---------- */
type Obj = Record<string, unknown>;
type Trial = {
  registry: string; registry_id: string; title: string; status: string;
  sponsor: string; sponsor_type: string; conditions: string[];
  interventions: Array<Obj>; phase: string[]; study_type: string;
  start_date?: string | null; completion_date?: string | null;
  first_posted?: string | null; last_updated?: string | null;
  country_names: string[]; source_url: string; retrieved_at?: string; raw: Obj;
};
type HistoryItem = {
  id: number; registry: string; registry_id: string; title: string; sponsor: string;
  change_type: string; changed_fields: string[]; previous: Obj | null; current: Obj;
  detected_at: string; source_last_updated?: string | null;
};
type Metadata = {
  trial_count: number; history_count: number;
  last_sync: { completed_at?: string | null; found?: number; saved?: number; error?: string | null } | null;
};
type DrawerTab = 'overview' | 'design' | 'eligibility' | 'outcomes' | 'locations' | 'history';

/* ---------- Small helpers ---------- */
const obj = (v: unknown): Obj => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (v === null || v === undefined ? '' : String(v));
const path = (o: unknown, p: string): unknown => p.split('.').reduce<unknown>((acc, key) => obj(acc)[key], o);

const SMALL_WORDS = new Set(['of', 'by', 'and', 'or', 'not', 'for', 'to', 'in']);
function humanize(value: string): string {
  if (!value) return '';
  const words = value.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').trim().toLowerCase().split(/\s+/);
  return words.map((w, i) => (i > 0 && SMALL_WORDS.has(w) ? w : i === 0 ? w[0].toUpperCase() + w.slice(1) : w)).join(' ');
}
function phaseLabel(phases?: string[]): string {
  const list = (phases || []).filter(Boolean);
  if (!list.length) return '—';
  if (list.every(p => p === 'NA')) return 'N/A';
  const nums = list.map(p => p === 'EARLY_PHASE1' ? 'Early 1' : p.replace('PHASE', ''));
  return 'Phase ' + nums.join('/');
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function fmtDate(value?: string | null): string {
  if (!value) return '—';
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(value);
  if (!m) return value;
  const month = MONTHS[Number(m[2]) - 1] || m[2];
  return m[3] ? `${Number(m[3])} ${month} ${m[1]}` : `${month} ${m[1]}`;
}
function fmtIST(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }).format(d);
}
function sponsorTypeLabel(type: string): string {
  const t = (type || '').toUpperCase();
  if (t === 'INDUSTRY') return 'Industry';
  if (t === 'OTHER_GOV' || t === 'FED' || t === 'NIH') return 'Government';
  if (t === 'NETWORK') return 'Network';
  if (t === 'INDIV') return 'Individual';
  if (t === 'OTHER') return 'Academic / other';
  return 'Unknown';
}
function sponsorGroup(type: string): 'industry' | 'academic' | 'government' {
  const label = sponsorTypeLabel(type);
  return label === 'Industry' ? 'industry' : label === 'Government' ? 'government' : 'academic';
}
function statusTone(status: string): string {
  switch (status) {
    case 'RECRUITING': case 'ENROLLING_BY_INVITATION': return 'green';
    case 'NOT_YET_RECRUITING': return 'blue';
    case 'ACTIVE_NOT_RECRUITING': return 'violet';
    case 'TERMINATED': case 'WITHDRAWN': case 'SUSPENDED': return 'red';
    case 'UNKNOWN': return 'amber';
    default: return '';
  }
}
function StatusPill({ status }: { status: string }) {
  return <span className={`pill ${statusTone(status)}`}>{status === 'UNKNOWN' ? 'Unknown status' : humanize(status) || '—'}</span>;
}

/* ---------- Change-history helpers ---------- */
function fieldLabel(rawPath: string): string {
  const parts = rawPath.replace(/^source\./, '').split('.')
    .filter(p => p && p !== 'protocolSection' && !/^\d+$/.test(p))
    .map(p => p.replace(/Module$/, '').replace(/Struct$/, '').replace(/Info$/, ''));
  const tail = parts.slice(-2).map(humanize);
  return tail.join(' › ') || 'Record';
}
const NORMALIZED_LABELS: Record<string, string> = {
  status: 'Status', title: 'Title', sponsor: 'Sponsor', sponsor_type: 'Sponsor type', phase: 'Phase',
  conditions: 'Conditions', interventions: 'Interventions', study_type: 'Study type', start_date: 'Start date',
  completion_date: 'Completion date', first_posted: 'First posted', last_updated: 'Last updated',
  country_names: 'Countries', source_url: 'Source link',
};
function changedLabels(item: HistoryItem): string[] {
  const labels = item.changed_fields
    .filter(f => f.startsWith('source.') && !f.includes('derivedSection'))
    .map(fieldLabel);
  const fallback = item.changed_fields.filter(f => NORMALIZED_LABELS[f]).map(f => NORMALIZED_LABELS[f]);
  return [...new Set(labels.length ? labels : fallback)];
}
function summarize(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) {
    if (!value.length) return '—';
    return value.map(v => (v && typeof v === 'object' ? Object.values(v as Obj).filter(x => typeof x !== 'object').map(String).join(' · ') : String(v))).join('; ');
  }
  if (typeof value === 'object') return Object.entries(value as Obj).map(([k, v]) => `${humanize(k)}: ${summarize(v)}`).join(', ');
  const s = String(value);
  return /^[A-Z][A-Z0-9_]+$/.test(s) ? humanize(s) : s;
}
function flattenLeaves(value: unknown, prefix = '', out: Map<string, string> = new Map()): Map<string, string> {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    for (const [k, v] of Object.entries(value as Obj)) flattenLeaves(v, prefix ? `${prefix}.${k}` : k, out);
  } else if (prefix) {
    out.set(prefix, summarize(value));
  }
  return out;
}
function computeDiff(prev: Obj | null, cur: Obj): Array<{ label: string; before: string; after: string }> {
  if (!prev) return [];
  const a = flattenLeaves(obj(prev.raw)); const b = flattenLeaves(obj(cur.raw));
  const keys = [...new Set([...a.keys(), ...b.keys()])].filter(k => !k.startsWith('derivedSection'));
  return keys.filter(k => a.get(k) !== b.get(k)).map(k => ({ label: fieldLabel(k), before: a.get(k) ?? '—', after: b.get(k) ?? '—' }));
}

/* ---------- CSV ---------- */
function downloadCsv(rows: Trial[]) {
  const headers = ['Trial ID', 'Title', 'Status', 'Phase', 'Sponsor', 'Sponsor type', 'Conditions', 'Interventions', 'Study type', 'Start date', 'Completion date', 'First posted', 'Last updated', 'Countries', 'Link'];
  const quote = (v: unknown) => `"${String(v ?? '').replaceAll('"', '""')}"`;
  const lines = rows.map(t => [
    t.registry_id, t.title, humanize(t.status), phaseLabel(t.phase), t.sponsor, sponsorTypeLabel(t.sponsor_type),
    t.conditions.join('; '), t.interventions.map(i => `${str(i.name)} (${humanize(str(i.type))})`).join('; '),
    humanize(t.study_type), t.start_date, t.completion_date, t.first_posted, t.last_updated, t.country_names.join('; '), t.source_url,
  ].map(quote).join(','));
  const blob = new Blob(['﻿' + [headers.map(quote).join(','), ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = 'fertility_trials.csv'; link.click();
  URL.revokeObjectURL(url);
}

/* ---------- Icons ---------- */
const SearchIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
const CloseIcon = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M6 6l12 12M18 6 6 18" /></svg>;
const DownloadIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 20h14" /></svg>;
const ExternalIcon = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></svg>;

/* ================================================================ */
export default function Home() {
  const [trials, setTrials] = useState<Trial[]>([]);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [metadata, setMetadata] = useState<Metadata | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  const [view, setView] = useState<'trials' | 'history'>('trials');
  const [query, setQuery] = useState('');
  const [sponsorType, setSponsorType] = useState('');
  const [status, setStatus] = useState('');
  const [phase, setPhase] = useState('');
  const [sponsor, setSponsor] = useState('');
  const [page, setPage] = useState(0);
  const [historyKind, setHistoryKind] = useState<'updated' | 'added'>('updated');
  const [historyPage, setHistoryPage] = useState(0);

  const [openId, setOpenId] = useState<string | null>(null);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('overview');

  useEffect(() => {
    const get = (name: string) => fetch(`${BASE_PATH}/data/${name}.json`).then(r => { if (!r.ok) throw new Error('The dataset has not been published yet.'); return r.json(); });
    Promise.all([get('trials'), get('history'), get('metadata')])
      .then(([t, h, m]) => { setTrials(t as Trial[]); setHistory(h as HistoryItem[]); setMetadata(m as Metadata); })
      .catch(e => setLoadError(e instanceof Error ? e.message : 'Could not load data.'))
      .finally(() => setLoading(false));
  }, []);

  // Deep link: #NCT01234567 opens that trial.
  useEffect(() => {
    if (loading) return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (id && trials.some(t => t.registry_id === id)) setOpenId(id);
  }, [loading, trials]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeTrial(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  function openTrial(id: string, tab: DrawerTab = 'overview') {
    setOpenId(id); setDrawerTab(tab);
    window.history.replaceState(null, '', `#${encodeURIComponent(id)}`);
  }
  function closeTrial() {
    setOpenId(null);
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }
  function resetFilters() { setQuery(''); setSponsorType(''); setStatus(''); setPhase(''); setSponsor(''); setPage(0); }

  const sponsors = useMemo(() => [...new Set(trials.map(t => t.sponsor).filter(Boolean))].sort((a, b) => a.localeCompare(b)), [trials]);
  const statuses = useMemo(() => [...new Set(trials.map(t => t.status).filter(Boolean))].sort(), [trials]);
  const phases = useMemo(() => [...new Set(trials.flatMap(t => t.phase || []))].sort(), [trials]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return trials.filter(t => {
      if (sponsorType && sponsorGroup(t.sponsor_type) !== sponsorType) return false;
      if (status && t.status !== status) return false;
      if (phase && !t.phase.includes(phase)) return false;
      if (sponsor && t.sponsor !== sponsor) return false;
      if (!q) return true;
      return [t.registry_id, t.title, t.sponsor, ...t.conditions, ...t.interventions.map(i => str(i.name))].join(' ').toLowerCase().includes(q);
    });
  }, [trials, query, sponsorType, status, phase, sponsor]);
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const filtersOn = Boolean(query || sponsorType || status || phase || sponsor);

  const updates = useMemo(() => history.filter(h => h.change_type === 'updated'), [history]);
  const additions = useMemo(() => history.filter(h => h.change_type !== 'updated'), [history]);
  const historyRows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = historyKind === 'updated' ? updates : additions;
    return q ? list.filter(h => `${h.registry_id} ${h.title} ${h.sponsor}`.toLowerCase().includes(q)) : list;
  }, [historyKind, updates, additions, query]);
  const historyPageRows = historyRows.slice(historyPage * PAGE_SIZE, (historyPage + 1) * PAGE_SIZE);

  const industryCount = trials.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const recruitingCount = trials.filter(t => ['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION'].includes(t.status)).length;
  const lastSync = metadata?.last_sync?.completed_at;
  const openTrialData = openId ? trials.find(t => t.registry_id === openId) || null : null;

  return <>
    <header className="topbar">
      <div className="wrap">
        <div className="brand">
          <div className="brand-mark">F</div>
          <div><h1>Fertility Trials Tracker</h1><p>Drug &amp; biologic infertility trials · 2015 onward</p></div>
        </div>
        <div className="sync-info">
          <span className={`dot ${loadError ? 'warn' : ''}`} />
          {loading ? 'Loading…' : loadError ? 'Data unavailable' : <>Updated {fmtIST(lastSync)} IST · refreshes daily at midnight</>}
          {ACTIONS_URL && <a href={ACTIONS_URL} target="_blank" rel="noreferrer" style={{ marginLeft: 6 }}>Run log</a>}
        </div>
      </div>
    </header>

    <main className="wrap">
      <section className="metrics">
        <Metric label="Trials tracked" value={loading ? '–' : trials.length.toLocaleString('en-IN')} sub="ClinicalTrials.gov" />
        <Metric label="Industry-sponsored" value={loading ? '–' : industryCount.toLocaleString('en-IN')} sub={trials.length ? `${Math.round((industryCount / trials.length) * 100)}% of all trials` : ''} />
        <Metric label="Open or upcoming" value={loading ? '–' : recruitingCount.toLocaleString('en-IN')} sub="Recruiting / not yet recruiting" />
        <Metric label="Changes detected" value={loading ? '–' : updates.length.toLocaleString('en-IN')} sub="Since tracking began" />
      </section>

      {loadError && <div className="card note" style={{ marginBottom: 16 }}>{loadError}</div>}

      <section className="card">
        <nav className="tabs">
          <button className={`tab ${view === 'trials' ? 'active' : ''}`} onClick={() => setView('trials')}>Trials <span className="count">{trials.length}</span></button>
          <button className={`tab ${view === 'history' ? 'active' : ''}`} onClick={() => setView('history')}>Update history <span className="count">{updates.length}</span></button>
        </nav>

        <div className="toolbar">
          <label className="search"><SearchIcon /><input className="field" placeholder={view === 'trials' ? 'Search by title, NCT ID, sponsor, drug or condition' : 'Search by trial, NCT ID or sponsor'} value={query} onChange={e => { setQuery(e.target.value); setPage(0); setHistoryPage(0); }} /></label>
          {view === 'trials' ? <>
            <select className="field" value={sponsorType} onChange={e => { setSponsorType(e.target.value); setPage(0); }} aria-label="Sponsor type">
              <option value="">All sponsor types</option><option value="industry">Industry</option><option value="academic">Academic / other</option><option value="government">Government</option>
            </select>
            <select className="field" value={status} onChange={e => { setStatus(e.target.value); setPage(0); }} aria-label="Status">
              <option value="">Any status</option>{statuses.map(s => <option key={s} value={s}>{humanize(s)}</option>)}
            </select>
            <select className="field" value={phase} onChange={e => { setPhase(e.target.value); setPage(0); }} aria-label="Phase">
              <option value="">Any phase</option>{phases.map(p => <option key={p} value={p}>{phaseLabel([p])}</option>)}
            </select>
            <select className="field" value={sponsor} onChange={e => { setSponsor(e.target.value); setPage(0); }} aria-label="Sponsor" style={{ maxWidth: 220 }}>
              <option value="">All sponsors</option>{sponsors.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </> : <div className="segmented">
            <button className={historyKind === 'updated' ? 'on' : ''} onClick={() => { setHistoryKind('updated'); setHistoryPage(0); }}>Changes ({updates.length})</button>
            <button className={historyKind === 'added' ? 'on' : ''} onClick={() => { setHistoryKind('added'); setHistoryPage(0); }}>New trials ({additions.length})</button>
          </div>}
        </div>

        {view === 'trials' ? <>
          <div className="resultline">
            <span>{loading ? 'Loading trials…' : `${filtered.length.toLocaleString('en-IN')} trial${filtered.length === 1 ? '' : 's'}`}{filtersOn && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={resetFilters}>Clear filters</button>}</span>
            <button className="btn" onClick={() => downloadCsv(filtered)} disabled={!filtered.length}><DownloadIcon /> Export CSV</button>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead><tr><th>Trial</th><th className="hide-sm">Sponsor</th><th className="hide-md">Phase</th><th>Status</th><th className="hide-md">First posted</th></tr></thead>
              <tbody>
                {pageRows.map(t => <tr key={t.registry_id} onClick={() => openTrial(t.registry_id)}>
                  <td style={{ minWidth: 280 }}><div className="t-title">{t.title || 'Untitled study'}</div><div className="t-meta"><span className="mono">{t.registry_id}</span>{t.conditions.length > 0 && <> · {t.conditions.slice(0, 2).join(', ')}{t.conditions.length > 2 ? ` +${t.conditions.length - 2}` : ''}</>}</div></td>
                  <td className="hide-sm" style={{ minWidth: 170 }}><div>{t.sponsor || '—'}</div><div className="t-meta">{sponsorGroup(t.sponsor_type) === 'industry' ? <span className="tag">Industry</span> : sponsorTypeLabel(t.sponsor_type)}</div></td>
                  <td className="hide-md nowrap">{phaseLabel(t.phase)}</td>
                  <td><StatusPill status={t.status} /></td>
                  <td className="hide-md nowrap">{fmtDate(t.first_posted)}</td>
                </tr>)}
              </tbody>
            </table>
            {!loading && !pageRows.length && <div className="empty"><strong>No trials match</strong>Try a different search or <a href="#" onClick={e => { e.preventDefault(); resetFilters(); }}>clear the filters</a>.</div>}
          </div>
          <Pager page={page} total={filtered.length} onChange={setPage} />
        </> : <>
          {historyKind === 'updated' && !updates.length && !loading ? <div className="empty"><strong>No changes detected yet</strong>Every night the tracker compares each trial with ClinicalTrials.gov.<br />When a sponsor edits a trial (status, dates, enrolment…), the change shows up here with old and new values.</div> : <>
            <div>
              {historyPageRows.map(h => {
                const labels = changedLabels(h);
                return <div key={h.id} className="event" onClick={() => openTrial(h.registry_id, 'history')}>
                  <div className="when">{fmtIST(h.detected_at)}</div>
                  <div style={{ minWidth: 0 }}>
                    <div className="t-title">{h.title || h.registry_id}</div>
                    <div className="t-meta"><span className="mono">{h.registry_id}</span> · {h.sponsor || '—'}</div>
                    {h.change_type === 'updated' && <div className="what">Changed: {labels.slice(0, 3).join(', ')}{labels.length > 3 ? ` and ${labels.length - 3} more` : ''}</div>}
                  </div>
                  <span className={`tag ${h.change_type === 'updated' ? '' : 'plain'}`}>{h.change_type === 'updated' ? `${labels.length} change${labels.length === 1 ? '' : 's'}` : 'Added'}</span>
                </div>;
              })}
              {!loading && !historyPageRows.length && <div className="empty"><strong>Nothing found</strong>No history entries match this search.</div>}
            </div>
            <Pager page={historyPage} total={historyRows.length} onChange={setHistoryPage} />
          </>}
        </>}
      </section>

      <footer className="footer">Data from the public ClinicalTrials.gov registry. Each trial links to its original record.</footer>
    </main>

    {openTrialData && <TrialDrawer trial={openTrialData} history={history.filter(h => h.registry_id === openTrialData.registry_id)} tab={drawerTab} onTab={setDrawerTab} onClose={closeTrial} />}
  </>;
}

/* ---------- Pieces ---------- */
function Metric({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return <div className="metric"><div className="label">{label}</div><div className="value">{value}</div>{sub && <div className="sub">{sub}</div>}</div>;
}

function Pager({ page, total, onChange }: { page: number; total: number; onChange: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (total <= PAGE_SIZE) return null;
  return <div className="pager">
    <span>{page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total.toLocaleString('en-IN')}</span>
    <div className="btns">
      <button className="btn" disabled={!page} onClick={() => onChange(page - 1)}>Previous</button>
      <span style={{ padding: '0 6px' }}>Page {page + 1} of {pages}</span>
      <button className="btn" disabled={page + 1 >= pages} onClick={() => onChange(page + 1)}>Next</button>
    </div>
  </div>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="section"><h3>{title}</h3>{children}</section>;
}
function Facts({ items }: { items: Array<[string, ReactNode]> }) {
  const shown = items.filter(([, v]) => v !== '' && v !== null && v !== undefined && v !== '—');
  if (!shown.length) return null;
  return <div className="facts">{shown.map(([k, v]) => <div className="fact" key={k}><div className="k">{k}</div><div className="v">{v}</div></div>)}</div>;
}
function cleanText(text: string): string {
  return text.replace(/\\([<>=*_\[\]()~^#+-])/g, '$1').replace(/\r/g, '');
}
function Criteria({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: string[] = [];
  const flush = () => { if (list.length) { blocks.push(<ul key={`ul${blocks.length}`}>{list.map((li, i) => <li key={i}>{li}</li>)}</ul>); list = []; } };
  cleanText(text).split('\n').map(l => l.trim()).filter(Boolean).forEach(line => {
    const bullet = /^([*\-•]|\d+[.)])\s+/.exec(line);
    if (bullet) list.push(line.slice(bullet[0].length));
    else if (/:$/.test(line) && line.length < 80) { flush(); blocks.push(<h4 key={`h${blocks.length}`}>{line.replace(/:$/, '')}</h4>); }
    else { flush(); blocks.push(<p key={`p${blocks.length}`}>{line}</p>); }
  });
  flush();
  return <div className="criteria">{blocks}</div>;
}

function TrialDrawer({ trial, history, tab, onTab, onClose }: { trial: Trial; history: HistoryItem[]; tab: DrawerTab; onTab: (t: DrawerTab) => void; onClose: () => void }) {
  const p = obj(trial.raw.protocolSection);
  const ident = obj(p.identificationModule);
  const statusM = obj(p.statusModule);
  const design = obj(p.designModule);
  const desc = obj(p.descriptionModule);
  const sponsorM = obj(p.sponsorCollaboratorsModule);
  const elig = obj(p.eligibilityModule);
  const outcomes = obj(p.outcomesModule);
  const contacts = obj(p.contactsLocationsModule);
  const armsM = obj(p.armsInterventionsModule);
  const locations = arr(contacts.locations).map(obj);
  const [showAllLocations, setShowAllLocations] = useState(false);
  const changes = history.filter(h => h.change_type === 'updated');

  const tabs: Array<[DrawerTab, string]> = [
    ['overview', 'Overview'], ['design', 'Design & treatments'], ['eligibility', 'Eligibility'],
    ['outcomes', 'Outcomes'], ['locations', `Locations${locations.length ? ` (${locations.length})` : ''}`],
    ['history', `Change history${changes.length ? ` (${changes.length})` : ''}`],
  ];
  const dateWithType = (s: unknown) => { const o = obj(s); const d = fmtDate(str(o.date)); return d === '—' ? '—' : `${d}${str(o.type) === 'ESTIMATED' ? ' (est.)' : ''}`; };
  const enrollment = obj(design.enrollmentInfo);

  return <>
    <div className="scrim" onClick={onClose} />
    <aside className="drawer" role="dialog" aria-modal="true" aria-label={trial.title}>
      <div className="d-head">
        <div className="d-top">
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <span className="mono" style={{ color: 'var(--muted)' }}>{trial.registry_id}</span>
            <StatusPill status={trial.status} />
            {sponsorGroup(trial.sponsor_type) === 'industry' && <span className="tag">Industry</span>}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <a className="btn" href={trial.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none', color: 'var(--text)' }}>ClinicalTrials.gov <ExternalIcon /></a>
            <button className="icon-btn" onClick={onClose} aria-label="Close"><CloseIcon /></button>
          </div>
        </div>
        <h2>{trial.title}</h2>
        <div className="sponsor">{trial.sponsor} · {phaseLabel(trial.phase)} · {humanize(trial.study_type)}</div>
        <nav className="d-tabs">{tabs.map(([key, label]) => <button key={key} className={`tab ${tab === key ? 'active' : ''}`} onClick={() => onTab(key)}>{label}</button>)}</nav>
      </div>

      <div className="d-body">
        {tab === 'overview' && <>
          {str(desc.briefSummary) && <Section title="Summary"><p className="prose">{cleanText(str(desc.briefSummary))}</p></Section>}
          <Section title="Key facts">
            <Facts items={[
              ['Sponsor', trial.sponsor], ['Sponsor type', sponsorTypeLabel(trial.sponsor_type)],
              ['Phase', phaseLabel(trial.phase)], ['Study type', humanize(trial.study_type)],
              ['Enrolment', enrollment.count ? `${enrollment.count} participants${str(enrollment.type) === 'ESTIMATED' ? ' (est.)' : ''}` : '—'],
              ['Countries', trial.country_names.join(', ') || '—'],
              ['Start', dateWithType(statusM.startDateStruct)], ['Primary completion', dateWithType(statusM.primaryCompletionDateStruct)],
              ['Completion', dateWithType(statusM.completionDateStruct)], ['First posted', fmtDate(trial.first_posted)],
              ['Last updated', fmtDate(trial.last_updated)], ['Official title', str(ident.officialTitle) || '—'],
              ['Other IDs', arr(ident.secondaryIdInfos).map(x => str(obj(x).id)).filter(Boolean).join(', ') || str(obj(ident.orgStudyIdInfo).id) || '—'],
              ['Collaborators', arr(sponsorM.collaborators).map(x => str(obj(x).name)).join(', ') || '—'],
              ['Why stopped', str(statusM.whyStopped) || '—'],
            ]} />
          </Section>
          <Section title="Conditions"><div className="chips">{trial.conditions.map(c => <span key={c} className="chip">{c}</span>)}</div></Section>
          {arr(obj(p.conditionsModule).keywords).length > 0 && <Section title="Keywords"><div className="chips">{arr(obj(p.conditionsModule).keywords).map(k => <span key={str(k)} className="chip">{str(k)}</span>)}</div></Section>}
          {str(desc.detailedDescription) && <Section title="Detailed description"><p className="prose">{cleanText(str(desc.detailedDescription))}</p></Section>}
        </>}

        {tab === 'design' && <>
          <Section title="Interventions">
            {arr(armsM.interventions).map((raw, i) => { const it = obj(raw); return <div className="box" key={i}>
              <div className="box-title">{str(it.name)} <span className="tag plain">{humanize(str(it.type))}</span></div>
              {arr(it.otherNames).length > 0 && <div className="t-meta">Also known as: {arr(it.otherNames).map(str).join(', ')}</div>}
              {str(it.description) && <p>{cleanText(str(it.description))}</p>}
            </div>; })}
          </Section>
          {arr(armsM.armGroups).length > 0 && <Section title="Study arms">
            {arr(armsM.armGroups).map((raw, i) => { const g = obj(raw); return <div className="box" key={i}>
              <div className="box-title">{str(g.label)} {str(g.type) && <span className="tag plain">{humanize(str(g.type))}</span>}</div>
              {str(g.description) && <p>{cleanText(str(g.description))}</p>}
              {arr(g.interventionNames).length > 0 && <div className="t-meta">Receives: {arr(g.interventionNames).map(str).join(', ')}</div>}
            </div>; })}
          </Section>}
          <Section title="Study design">
            <Facts items={[
              ['Allocation', humanize(str(path(design, 'designInfo.allocation'))) || '—'],
              ['Intervention model', humanize(str(path(design, 'designInfo.interventionModel'))) || '—'],
              ['Primary purpose', humanize(str(path(design, 'designInfo.primaryPurpose'))) || '—'],
              ['Masking', humanize(str(path(design, 'designInfo.maskingInfo.masking'))) || '—'],
              ['Who is masked', arr(path(design, 'designInfo.maskingInfo.whoMasked')).map(x => humanize(str(x))).join(', ') || '—'],
              ['Model description', str(path(design, 'designInfo.interventionModelDescription')) || '—'],
            ]} />
          </Section>
        </>}

        {tab === 'eligibility' && <>
          <Section title="Who can take part">
            <Facts items={[
              ['Sex', humanize(str(elig.sex)) || '—'], ['Age', [str(elig.minimumAge), str(elig.maximumAge)].filter(Boolean).join(' – ') || '—'],
              ['Healthy volunteers', elig.healthyVolunteers === undefined ? '—' : elig.healthyVolunteers ? 'Accepted' : 'Not accepted'],
              ['Age groups', arr(elig.stdAges).map(x => humanize(str(x))).join(', ') || '—'],
            ]} />
          </Section>
          {str(elig.eligibilityCriteria) ? <Section title="Criteria"><Criteria text={str(elig.eligibilityCriteria)} /></Section> : <div className="note">No eligibility criteria listed.</div>}
        </>}

        {tab === 'outcomes' && <>
          {(['primaryOutcomes', 'secondaryOutcomes', 'otherOutcomes'] as const).map(key => arr(outcomes[key]).length > 0 && <Section key={key} title={key === 'primaryOutcomes' ? 'Primary outcomes' : key === 'secondaryOutcomes' ? 'Secondary outcomes' : 'Other outcomes'}>
            {arr(outcomes[key]).map((raw, i) => { const o = obj(raw); return <div className="outcome" key={i}>
              <div className="m">{cleanText(str(o.measure))}</div>
              {str(o.description) && <p style={{ color: '#4b5563', margin: '4px 0 0', fontSize: 13.5 }}>{cleanText(str(o.description))}</p>}
              {str(o.timeFrame) && <div className="tf">Time frame: {str(o.timeFrame)}</div>}
            </div>; })}
          </Section>)}
          {!arr(outcomes.primaryOutcomes).length && !arr(outcomes.secondaryOutcomes).length && <div className="note">No outcome measures listed.</div>}
          {Boolean(trial.raw.hasResults) && <div className="note">Results have been posted for this trial. <a href={`${trial.source_url}?tab=results`} target="_blank" rel="noreferrer">View results on ClinicalTrials.gov</a></div>}
        </>}

        {tab === 'locations' && <>
          {arr(contacts.centralContacts).length > 0 && <Section title="Contacts">
            {arr(contacts.centralContacts).map((raw, i) => { const c = obj(raw); return <div className="box" key={i}><div className="box-title">{str(c.name) || 'Study contact'}</div><div className="t-meta">{[str(c.phone), str(c.email)].filter(Boolean).join(' · ')}</div></div>; })}
          </Section>}
          {arr(contacts.overallOfficials).length > 0 && <Section title="Investigators">
            {arr(contacts.overallOfficials).map((raw, i) => { const c = obj(raw); return <div key={i} style={{ marginBottom: 6 }}><strong>{str(c.name)}</strong> <span className="t-meta">· {humanize(str(c.role))}{str(c.affiliation) ? ` · ${str(c.affiliation)}` : ''}</span></div>; })}
          </Section>}
          <Section title="Sites">
            {locations.length ? <>
              <table className="mini"><thead><tr><th>Facility</th><th>City</th><th>Country</th></tr></thead>
                <tbody>{(showAllLocations ? locations : locations.slice(0, 25)).map((l, i) => <tr key={i}><td>{str(l.facility) || '—'}</td><td>{[str(l.city), str(l.state)].filter(Boolean).join(', ') || '—'}</td><td>{str(l.country) || '—'}</td></tr>)}</tbody>
              </table>
              {locations.length > 25 && !showAllLocations && <button className="btn" style={{ marginTop: 10 }} onClick={() => setShowAllLocations(true)}>Show all {locations.length} sites</button>}
            </> : <div className="note">No study sites listed.</div>}
          </Section>
        </>}

        {tab === 'history' && <>
          {history.length === 0 && <div className="note">No history recorded for this trial yet.</div>}
          {[...history].sort((a, b) => b.id - a.id).map(h => {
            const diff = computeDiff(h.previous, h.current);
            return <div className="timeline-item" key={h.id}>
              <div style={{ fontWeight: 600 }}>{h.change_type === 'updated' ? `${diff.length} field${diff.length === 1 ? '' : 's'} changed` : 'Added to tracker'}</div>
              <div className="t-meta" style={{ marginBottom: 10 }}>Detected {fmtIST(h.detected_at)} IST{h.source_last_updated ? ` · registry updated ${fmtDate(h.source_last_updated)}` : ''}</div>
              {h.change_type === 'updated' && diff.length > 0 && <table className="mini">
                <thead><tr><th style={{ width: '30%' }}>Field</th><th>Before</th><th>After</th></tr></thead>
                <tbody>{diff.map((d, i) => <tr key={i}><td style={{ fontWeight: 550 }}>{d.label}</td><td><span className="diff-old">{d.before}</span></td><td><span className="diff-new">{d.after}</span></td></tr>)}</tbody>
              </table>}
              {h.change_type !== 'updated' && <div className="note">This is the first version saved. Future edits by the sponsor will appear here as before/after changes.</div>}
            </div>;
          })}
        </>}
      </div>
    </aside>
  </>;
}
