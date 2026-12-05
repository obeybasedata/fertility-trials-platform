'use client';

import { useEffect, useMemo, useState } from 'react';
import type { CSSProperties } from 'react';

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH || '';
const ACTIONS_URL = process.env.NEXT_PUBLIC_GITHUB_ACTIONS_URL || '#';

type Trial = {
  registry: string;
  registry_id: string;
  title: string;
  status: string;
  sponsor: string;
  sponsor_type: string;
  conditions: string[];
  interventions: Array<Record<string, unknown>>;
  phase: string[];
  study_type: string;
  start_date?: string | null;
  completion_date?: string | null;
  first_posted?: string | null;
  last_updated?: string | null;
  country_names: string[];
  source_url: string;
  retrieved_at?: string;
  raw: Record<string, unknown>;
};
type Snapshot = Record<string, unknown>;
type HistoryItem = {
  id: number;
  registry: string;
  registry_id: string;
  title: string;
  sponsor: string;
  change_type: string;
  changed_fields: string[];
  previous: Snapshot | null;
  current: Snapshot;
  detected_at: string;
  source_last_updated?: string | null;
};
type Metadata = {
  trial_count: number;
  history_count: number;
  last_sync: { completed_at?: string | null; found?: number; saved?: number; error?: string | null } | null;
};

const styles: Record<string, CSSProperties> = {
  panel: { background: '#fff', border: '1px solid #e6eaf1', borderRadius: 16, padding: 20 },
  input: { border: '1px solid #dce2ec', borderRadius: 9, padding: '10px 12px', fontSize: 14, minWidth: 0, background: '#fff', color: '#172033' },
  button: { border: 0, borderRadius: 9, padding: '10px 14px', background: '#4e5fd0', color: '#fff', fontWeight: 700, cursor: 'pointer', textDecoration: 'none', display: 'inline-block' },
  cell: { padding: '12px 13px', borderBottom: '1px solid #edf0f5', textAlign: 'left', verticalAlign: 'top', fontSize: 13 },
};

function joinList(values?: string[]) { return values?.join(', ') || '—'; }
function prettyLabel(value: string) {
  return value.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_-]/g, ' ').replace(/^./, letter => letter.toUpperCase());
}
function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}
function flattenRecord(value: unknown, prefix = ''): Array<{ path: string; value: unknown }> {
  if (Array.isArray(value)) {
    if (!value.length) return [{ path: prefix || 'Value', value: '(empty list)' }];
    return value.flatMap((item, index) => flattenRecord(item, `${prefix}[${index + 1}]`));
  }
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (!entries.length) return [{ path: prefix || 'Value', value: '(empty)' }];
    return entries.flatMap(([key, item]) => flattenRecord(item, prefix ? `${prefix} › ${key}` : key));
  }
  return [{ path: prefix || 'Value', value }];
}
function changedValues(previous: Snapshot, current: Snapshot) {
  const before = new Map(flattenRecord(previous).map(item => [item.path, displayValue(item.value)]));
  const after = new Map(flattenRecord(current).map(item => [item.path, displayValue(item.value)]));
  return [...new Set([...before.keys(), ...after.keys()])]
    .filter(path => path !== 'retrieved_at' && before.get(path) !== after.get(path))
    .map(path => ({ path, oldValue: before.get(path) ?? '—', newValue: after.get(path) ?? '—' }));
}
function localTime(value?: string | null) {
  if (!value) return 'Not available';
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }).format(new Date(value)) + ' IST';
}
function downloadCsv(rows: Trial[]) {
  const headers = ['registry', 'registry_id', 'title', 'status', 'sponsor', 'sponsor_type', 'conditions', 'interventions', 'phase', 'study_type', 'start_date', 'completion_date', 'first_posted', 'last_updated', 'country_names', 'source_url'];
  const quote = (value: unknown) => `"${String(value ?? '').replaceAll('"', '""')}"`;
  const lines = [headers.map(quote).join(','), ...rows.map(trial => headers.map(key => {
    const value = trial[key as keyof Trial];
    return quote(Array.isArray(value) ? value.map(item => typeof item === 'object' ? JSON.stringify(item) : item).join('; ') : value);
  }).join(','))];
  const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'fertility_trials.csv';
  link.click();
  URL.revokeObjectURL(url);
}

export default function Home() {
  const [trials, setTrials] = useState<Trial[]>([]);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [metadata, setMetadata] = useState<Metadata | null>(null);
  const [loadError, setLoadError] = useState('');
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [sponsor, setSponsor] = useState('');
  const [status, setStatus] = useState('');
  const [phase, setPhase] = useState('');
  const [industryOnly, setIndustryOnly] = useState(false);
  const [historyType, setHistoryType] = useState('');
  const [activeView, setActiveView] = useState<'trials' | 'history'>('trials');
  const [page, setPage] = useState(0);
  const [historyPage, setHistoryPage] = useState(0);
  const [selected, setSelected] = useState<Trial | null>(null);
  const [historySelected, setHistorySelected] = useState<HistoryItem | null>(null);
  const pageSize = 25;

  useEffect(() => {
    Promise.all([
      fetch(`${BASE_PATH}/data/trials.json`).then(response => { if (!response.ok) throw new Error('Trial data is not published yet.'); return response.json(); }),
      fetch(`${BASE_PATH}/data/history.json`).then(response => { if (!response.ok) throw new Error('Update history is not published yet.'); return response.json(); }),
      fetch(`${BASE_PATH}/data/metadata.json`).then(response => { if (!response.ok) throw new Error('Sync metadata is not published yet.'); return response.json(); }),
    ]).then(([trialData, historyData, meta]) => {
      setTrials(trialData as Trial[]);
      setHistory(historyData as HistoryItem[]);
      setMetadata(meta as Metadata);
    }).catch(error => setLoadError(error instanceof Error ? error.message : 'Could not load trial data.'))
      .finally(() => setLoading(false));
  }, []);

  const sponsors = useMemo(() => [...new Set(trials.map(trial => trial.sponsor).filter(Boolean))].sort((a, b) => a.localeCompare(b)), [trials]);
  const filteredTrials = useMemo(() => trials.filter(trial => {
    const text = [trial.registry_id, trial.title, trial.sponsor, ...trial.conditions, ...trial.interventions.map(item => String(item.name || ''))].join(' ').toLowerCase();
    return (!query || text.includes(query.toLowerCase()))
      && (!sponsor || trial.sponsor === sponsor)
      && (!status || trial.status === status)
      && (!phase || trial.phase.includes(phase))
      && (!industryOnly || trial.sponsor_type.toUpperCase() === 'INDUSTRY');
  }), [trials, query, sponsor, status, phase, industryOnly]);
  const visibleTrials = filteredTrials.slice(page * pageSize, (page + 1) * pageSize);
  const filteredHistory = useMemo(() => history.filter(item => {
    const text = `${item.registry_id} ${item.title} ${item.sponsor}`.toLowerCase();
    return (!query || text.includes(query.toLowerCase()))
      && (!sponsor || item.sponsor === sponsor)
      && (!historyType || item.change_type === historyType);
  }), [history, query, sponsor, historyType]);
  const visibleHistory = filteredHistory.slice(historyPage * pageSize, (historyPage + 1) * pageSize);
  const lastSync = metadata?.last_sync?.completed_at;

  function changeFilter(setter: (value: string) => void, value: string) {
    setter(value);
    setPage(0);
    setHistoryPage(0);
  }

  return <main style={{ maxWidth: 1240, margin: '0 auto', padding: '36px 22px 60px' }}>
    <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
      <div><p style={{ color: '#5367d9', fontWeight: 700, letterSpacing: 1.4, fontSize: 12, margin: '0 0 8px' }}>CLINICAL TRIAL INTELLIGENCE</p><h1 style={{ fontSize: 34, margin: '0 0 8px' }}>Fertility Trials</h1><p style={{ color: '#657086', margin: 0 }}>Drug-based infertility research · 2015–present</p></div>
      <span style={{ background: loadError ? '#fff1e8' : '#e8f5ee', color: loadError ? '#a45b25' : '#22774b', borderRadius: 999, padding: '10px 14px', fontSize: 13 }}>{loading ? 'Loading published data…' : loadError ? 'Data unavailable' : 'GitHub Pages · live dataset'}</span>
    </header>

    <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(190px,1fr))', gap: 14, marginTop: 25 }}>
      {[['Stored trials', loading ? '…' : String(metadata?.trial_count ?? trials.length)], ['History events', loading ? '…' : String(metadata?.history_count ?? history.length)], ['Latest sync', lastSync ? localTime(lastSync) : 'Waiting for first sync'], ['Next update', 'Daily · 12:00 AM IST']].map(([label, value]) => <article key={label} style={{ ...styles.panel, padding: 18 }}><p style={{ color: '#7a8497', fontSize: 13, margin: '0 0 10px' }}>{label}</p><strong style={{ fontSize: label === 'Latest sync' ? 15 : 21 }}>{value}</strong></article>)}
    </section>

    <section style={{ ...styles.panel, marginTop: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}><div><h2 style={{ margin: '0 0 6px', fontSize: 22 }}>Automatic data updates</h2><p style={{ color: '#6b7588', margin: 0 }}>GitHub Actions refreshes ClinicalTrials.gov data and republishes this site each day.</p><p style={{ color: '#68748a', fontSize: 12, margin: '7px 0 0' }}>Scheduled for midnight India time. GitHub may start scheduled runs a little later during busy periods.</p></div><a href={ACTIONS_URL} target="_blank" rel="noreferrer" style={styles.button}>Sync history & run logs</a></div>
      {loadError && <p role="alert" style={{ color: '#9a3412', background: '#fff7ed', padding: 12, borderRadius: 9 }}>{loadError}</p>}
    </section>

    <section style={{ ...styles.panel, marginTop: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}><div><h2 style={{ margin: '0 0 6px', fontSize: 22 }}>Trials data & update history</h2><p style={{ color: '#6b7588', margin: 0, fontSize: 14 }}>Search the collected trials, filter by sponsor, and compare old and new source values.</p></div><div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}><button onClick={() => { setActiveView('trials'); setPage(0); }} style={{ ...styles.button, background: activeView === 'trials' ? '#4e5fd0' : '#eef1fb', color: activeView === 'trials' ? '#fff' : '#4e5fd0' }}>Trials Data</button><button onClick={() => { setActiveView('history'); setHistoryPage(0); }} style={{ ...styles.button, background: activeView === 'history' ? '#4e5fd0' : '#eef1fb', color: activeView === 'history' ? '#fff' : '#4e5fd0' }}>Update History ({history.length})</button>{activeView === 'trials' && <button onClick={() => downloadCsv(filteredTrials)} style={styles.button}>Export CSV</button>}</div></div>

      {activeView === 'trials' ? <>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(175px,1fr))', gap: 10, marginTop: 18 }}>
          <input aria-label="Search trials" placeholder="Search title, ID, sponsor…" value={query} onChange={event => changeFilter(setQuery, event.target.value)} style={styles.input} />
          <select aria-label="Sponsor filter" value={sponsor} onChange={event => changeFilter(setSponsor, event.target.value)} style={styles.input}><option value="">All sponsors</option>{sponsors.map(name => <option key={name} value={name}>{name}</option>)}</select>
          <select aria-label="Study status filter" value={status} onChange={event => changeFilter(setStatus, event.target.value)} style={styles.input}><option value="">All statuses</option>{[...new Set(trials.map(item => item.status).filter(Boolean))].sort().map(value => <option key={value} value={value}>{prettyLabel(value)}</option>)}</select>
          <select aria-label="Phase filter" value={phase} onChange={event => changeFilter(setPhase, event.target.value)} style={styles.input}><option value="">All phases</option>{[...new Set(trials.flatMap(item => item.phase || []))].sort().map(value => <option key={value} value={value}>{prettyLabel(value)}</option>)}</select>
        </div>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 13, fontSize: 13, color: '#4f5b70' }}><input type="checkbox" checked={industryOnly} onChange={event => { setIndustryOnly(event.target.checked); setPage(0); }} /> Industry sponsors only</label>
        <div style={{ marginTop: 16, overflowX: 'auto', border: '1px solid #edf0f5', borderRadius: 10 }}><table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 850 }}><thead style={{ background: '#f8f9fc' }}><tr>{['Trial ID / source', 'Trial title', 'Sponsor', 'Phase', 'Status', 'First posted', 'Details'].map(title => <th key={title} style={{ ...styles.cell, fontSize: 12, color: '#657086', fontWeight: 700 }}>{title}</th>)}</tr></thead><tbody>
          {visibleTrials.map(trial => <tr key={`${trial.registry}:${trial.registry_id}`}><td style={styles.cell}><a href={trial.source_url} target="_blank" rel="noreferrer" style={{ color: '#4e5fd0', fontWeight: 700 }}>{trial.registry_id}</a><div style={{ fontSize: 11, color: '#8791a2', marginTop: 4 }}>{trial.registry}</div></td><td style={{ ...styles.cell, minWidth: 260 }}>{trial.title || 'Untitled study'}<div style={{ fontSize: 11, color: '#8791a2', marginTop: 5 }}>{joinList(trial.conditions).slice(0, 180)}</div></td><td style={{ ...styles.cell, minWidth: 160 }}>{trial.sponsor || '—'}<div style={{ fontSize: 11, color: '#8791a2', marginTop: 4 }}>{trial.sponsor_type || 'Unknown sponsor type'}</div></td><td style={styles.cell}>{joinList(trial.phase)}</td><td style={styles.cell}>{prettyLabel(trial.status || '—')}</td><td style={styles.cell}>{trial.first_posted || '—'}</td><td style={styles.cell}><button onClick={() => setSelected(trial)} style={{ ...styles.input, cursor: 'pointer', color: '#4e5fd0' }}>View</button></td></tr>)}
          {!visibleTrials.length && <tr><td colSpan={7} style={{ padding: 30, textAlign: 'center', color: '#7a8497' }}>{loading ? 'Loading trial records…' : 'No trials match these filters.'}</td></tr>}
        </tbody></table></div>
        <Pager page={page} pageSize={pageSize} total={filteredTrials.length} onChange={setPage} />
      </> : <>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', margin: '18px 0 12px' }}><input aria-label="Search history" placeholder="Search history by ID, title, sponsor…" value={query} onChange={event => changeFilter(setQuery, event.target.value)} style={styles.input} /><select aria-label="History sponsor filter" value={sponsor} onChange={event => changeFilter(setSponsor, event.target.value)} style={styles.input}><option value="">All sponsors</option>{sponsors.map(name => <option key={name} value={name}>{name}</option>)}</select><select aria-label="History type filter" value={historyType} onChange={event => { setHistoryType(event.target.value); setHistoryPage(0); }} style={styles.input}><option value="">All history events</option><option value="updated">Updated records</option><option value="first_seen">First collected</option><option value="baseline">Baseline snapshots</option></select><span style={{ fontSize: 12, color: '#68748a' }}>History starts from the first saved project snapshot.</span></div>
        <div style={{ overflowX: 'auto', border: '1px solid #edf0f5', borderRadius: 10 }}><table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 850 }}><thead style={{ background: '#f8f9fc' }}><tr>{['Detected at (IST)', 'Trial ID', 'Sponsor', 'Event', 'CT.gov last updated', 'Changed fields', 'Values'].map(title => <th key={title} style={{ ...styles.cell, fontSize: 12, color: '#657086', fontWeight: 700 }}>{title}</th>)}</tr></thead><tbody>
          {visibleHistory.map(item => <tr key={item.id}><td style={styles.cell}>{localTime(item.detected_at)}</td><td style={styles.cell}><a href={`https://clinicaltrials.gov/study/${item.registry_id}`} target="_blank" rel="noreferrer">{item.registry_id}</a><div style={{ fontSize: 11, color: '#8791a2', marginTop: 3 }}>{item.title}</div></td><td style={styles.cell}>{item.sponsor || '—'}</td><td style={styles.cell}>{prettyLabel(item.change_type)}</td><td style={styles.cell}>{item.source_last_updated || '—'}</td><td style={{ ...styles.cell, maxWidth: 260 }}>{item.changed_fields.join(', ') || 'Baseline snapshot'}</td><td style={styles.cell}><button onClick={() => setHistorySelected(item)} style={{ ...styles.input, cursor: 'pointer', color: '#4e5fd0' }}>Compare</button></td></tr>)}
          {!visibleHistory.length && <tr><td colSpan={7} style={{ padding: 30, textAlign: 'center', color: '#7a8497' }}>{loading ? 'Loading update history…' : 'No history events match these filters.'}</td></tr>}
        </tbody></table></div>
        <Pager page={historyPage} pageSize={pageSize} total={filteredHistory.length} onChange={setHistoryPage} />
      </>}
    </section>

    {selected && <div onClick={() => setSelected(null)} style={overlay}><div onClick={event => event.stopPropagation()} style={modal}><div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}><div><div style={{ fontSize: 12, color: '#5367d9', fontWeight: 700 }}>{selected.registry} · {selected.registry_id}</div><h2 style={{ fontSize: 23, lineHeight: 1.35, margin: '8px 0 12px' }}>{selected.title}</h2></div><button onClick={() => setSelected(null)} style={styles.input}>Close</button></div><p style={{ fontSize: 13, color: '#6b7588' }}>Original record: <a href={selected.source_url} target="_blank" rel="noreferrer">Open ClinicalTrials.gov page</a></p><div style={detailsGrid}>{[['Sponsor', selected.sponsor], ['Sponsor type', selected.sponsor_type], ['Status', prettyLabel(selected.status)], ['Phase', joinList(selected.phase)], ['Study type', selected.study_type], ['First posted', selected.first_posted || '—'], ['Study start', selected.start_date || '—'], ['Completion', selected.completion_date || '—'], ['Last updated', selected.last_updated || '—'], ['Countries', joinList(selected.country_names)]].map(([label, value]) => <div key={label} style={summaryCard}><div style={mutedLabel}>{label}</div><div style={{ fontSize: 14, fontWeight: 600, overflowWrap: 'anywhere' }}>{String(value || '—')}</div></div>)}</div><h3>Conditions</h3><p style={{ lineHeight: 1.7 }}>{joinList(selected.conditions)}</p><h3>Interventions</h3>{selected.interventions.map((item, index) => <div key={index} style={{ padding: '10px 0', borderBottom: '1px solid #edf0f5' }}><strong>{String(item.name || 'Unnamed intervention')}</strong><span style={{ fontSize: 12, color: '#7a8497' }}> ({String(item.type || 'Type not listed')})</span>{Boolean(item.description) && <p style={{ fontSize: 13, lineHeight: 1.6 }}>{String(item.description)}</p>}</div>)}<section style={{ marginTop: 22 }}><h3>Complete study details</h3><p style={{ fontSize: 13, color: '#68748a' }}>All available ClinicalTrials.gov source fields, grouped by module.</p>{Object.entries(selected.raw || {}).map(([section, value]) => { const rows = flattenRecord(value); return <details key={section} open style={{ margin: '10px 0', border: '1px solid #e6eaf1', borderRadius: 10, padding: '11px 13px' }}><summary style={{ cursor: 'pointer', fontWeight: 700 }}>{prettyLabel(section)} <span style={{ fontWeight: 400, color: '#778197' }}>({rows.length} fields)</span></summary><div style={detailsGrid}>{rows.map((row, index) => <div key={`${row.path}-${index}`} style={summaryCard}><div style={mutedLabel}>{row.path.split(' › ').map(prettyLabel).join(' › ')}</div><div style={{ fontSize: 13, lineHeight: 1.55, overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>{displayValue(row.value)}</div></div>)}</div></details>})}<details style={{ marginTop: 12 }}><summary style={{ cursor: 'pointer', fontWeight: 700 }}>View original source JSON</summary><pre style={jsonStyle}>{JSON.stringify(selected.raw, null, 2)}</pre></details></section></div></div>}

    {historySelected && <div onClick={() => setHistorySelected(null)} style={overlay}><div onClick={event => event.stopPropagation()} style={{ ...modal, maxWidth: 1050 }}><div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}><div><h2 style={{ margin: '0 0 5px' }}>Trial update comparison</h2><div style={{ fontSize: 13, color: '#68748a' }}>{historySelected.registry_id} · {prettyLabel(historySelected.change_type)} · {localTime(historySelected.detected_at)}</div></div><button onClick={() => setHistorySelected(null)} style={styles.input}>Close</button></div><p><strong>Sponsor:</strong> {historySelected.sponsor || '—'}</p>{historySelected.previous ? <><h3>Old and new values</h3><div style={{ overflowX: 'auto', border: '1px solid #edf0f5', borderRadius: 9 }}><table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 620 }}><thead style={{ background: '#f8f9fc' }}><tr>{['Source field', 'Old value', 'New value'].map(label => <th key={label} style={styles.cell}>{label}</th>)}</tr></thead><tbody>{changedValues(historySelected.previous, historySelected.current).map(change => <tr key={change.path}><td style={{ ...styles.cell, fontWeight: 600 }}>{change.path.split(' › ').map(prettyLabel).join(' › ')}</td><td style={{ ...styles.cell, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{change.oldValue}</td><td style={{ ...styles.cell, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{change.newValue}</td></tr>)}</tbody></table></div></> : <p style={{ padding: 12, background: '#f7f8fc', borderRadius: 8 }}>This is the first saved snapshot for this trial, so no earlier version is available.</p>}<details style={{ marginTop: 14 }}><summary style={{ cursor: 'pointer', fontWeight: 700 }}>Show full old and new snapshots</summary><div style={detailsGrid}><div><h3>Previous snapshot</h3><pre style={jsonStyle}>{historySelected.previous ? JSON.stringify(historySelected.previous, null, 2) : 'No previous snapshot.'}</pre></div><div><h3>New/current snapshot</h3><pre style={jsonStyle}>{JSON.stringify(historySelected.current, null, 2)}</pre></div></div></details></div></div>}

    <footer style={{ color: '#8b94a5', fontSize: 12, marginTop: 22 }}>Public research dashboard · Daily static data publication · Registry records link to their original source.</footer>
  </main>;
}

function Pager({ page, pageSize, total, onChange }: { page: number; pageSize: number; total: number; onChange: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginTop: 14 }}><span style={{ fontSize: 13, color: '#6b7588' }}>Showing {total ? page * pageSize + 1 : 0}–{Math.min((page + 1) * pageSize, total)} of {total}</span><div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><button disabled={!page} onClick={() => onChange(Math.max(0, page - 1))} style={styles.input}>Previous</button><span style={{ fontSize: 13, color: '#6b7588' }}>Page {page + 1} / {pages}</span><button disabled={page + 1 >= pages} onClick={() => onChange(Math.min(pages - 1, page + 1))} style={styles.input}>Next</button></div></div>;
}

const overlay: CSSProperties = { position: 'fixed', inset: 0, background: 'rgba(15,23,42,.5)', display: 'flex', justifyContent: 'center', alignItems: 'center', padding: 18, zIndex: 50 };
const modal: CSSProperties = { background: '#fff', borderRadius: 16, maxWidth: 960, width: '100%', maxHeight: '90vh', overflow: 'auto', padding: 24, boxShadow: '0 20px 70px rgba(0,0,0,.2)' };
const detailsGrid: CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(220px,1fr))', gap: 9, marginTop: 12 };
const summaryCard: CSSProperties = { background: '#f7f8fc', padding: 11, borderRadius: 8 };
const mutedLabel: CSSProperties = { fontSize: 11, color: '#718096', marginBottom: 5 };
const jsonStyle: CSSProperties = { whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: '#f7f8fc', padding: 12, borderRadius: 9, fontSize: 11, maxHeight: 420, overflow: 'auto' };
