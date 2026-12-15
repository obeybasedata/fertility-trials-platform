'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { ChangeDetails, changeSummary } from '../components/ChangeLog';
import { ManualEdits } from '../components/ManualEdits';
import { trialHistoryHref, trialHref } from '../components/TrialDetail';
import { DownloadIcon, Metric, Pager, SearchIcon, TopBar } from '../components/ui';
import { downloadXlsx } from '../lib/xlsx';
import type { FieldChange, HistoryItem, Trial } from '../lib/data';
import { PAGE_SIZE, diffOf, fmtDate, fmtIST, sponsorGroup, useDataset, useHistory, usePersistentState } from '../lib/data';

type Row = { h: HistoryItem; diff: FieldChange[]; trial?: Trial };
const DAY = 86400000;
const PERIODS: Array<[string, string, number]> = [['7', 'Last 7 days', 7], ['30', 'Last 30 days', 30], ['90', 'Last 90 days', 90], ['365', 'Last 12 months', 365], ['all', 'All time', 0]];
const dayKey = (iso: string) => new Date(iso).toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Asia/Kolkata' });

export default function ChangesPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const history = useHistory(true);
  const [query, setQuery] = usePersistentState('changes.query', '');
  const [kind, setKind] = usePersistentState<'updated' | 'added' | 'manual'>('changes.kind', 'updated');
  const [period, setPeriod] = usePersistentState('changes.period', '30');
  const [registry, setRegistry] = usePersistentState('changes.registry', '');
  const [field, setField] = usePersistentState('changes.field', '');
  const [industryOnly, setIndustryOnly] = usePersistentState('changes.industry', false);
  const [page, setPage] = usePersistentState('changes.page', 0);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const reset = () => setPage(0);

  const trialsById = useMemo(() => new Map(trials.map(t => [t.registry_id, t])), [trials]);
  const rows: Row[] = useMemo(() => {
    if (!history) return [];
    return history.filter(h => trialsById.has(h.registry_id)).map(h => ({ h, diff: h.change_type === 'updated' ? diffOf(h) : [], trial: trialsById.get(h.registry_id) }))
      .sort((a, b) => b.h.detected_at.localeCompare(a.h.detected_at) || b.h.id - a.h.id);
  }, [history, trialsById]);
  // The first day a registry was synced, every trial in it was saved at once: that is the starting
  // point, not news. "New trials" are those that appeared in a registry after its first sync.
  const firstDay = useMemo(() => {
    const m = new Map<string, string>();
    rows.forEach(r => { const d = r.h.detected_at.slice(0, 10); if (!m.has(r.h.registry) || d < m.get(r.h.registry)!) m.set(r.h.registry, d); });
    return m;
  }, [rows]);
  const changes = useMemo(() => rows.filter(r => r.h.change_type === 'updated' && r.diff.length > 0), [rows]);
  const added = useMemo(() => rows.filter(r => r.h.change_type !== 'updated' && r.h.detected_at.slice(0, 10) > (firstDay.get(r.h.registry) || '')), [rows, firstDay]);
  const since = (days: number) => Date.now() - days * DAY;
  const inLast = (list: Row[], days: number) => list.filter(r => new Date(r.h.detected_at).getTime() >= since(days)).length;
  const fields = useMemo(() => {
    const c = new Map<string, number>();
    changes.forEach(r => new Set(r.diff.map(d => d.label)).forEach(l => c.set(l, (c.get(l) || 0) + 1)));
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 40);
  }, [changes]);
  const registries = useMemo(() => [...new Set(rows.map(r => r.h.registry))].sort(), [rows]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const days = PERIODS.find(p => p[0] === period)?.[2] || 0;
    return (kind === 'updated' ? changes : added).filter(r => (!days || new Date(r.h.detected_at).getTime() >= since(days))
      && (!registry || r.h.registry === registry)
      && (!industryOnly || sponsorGroup(r.trial?.sponsor_type || '') === 'industry')
      && (kind !== 'updated' || !field || r.diff.some(d => d.label === field))
      && (!q || `${r.h.registry_id} ${r.h.title} ${r.h.sponsor}`.toLowerCase().includes(q)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, changes, added, period, registry, industryOnly, field, query]);
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const filtersOn = Boolean(query || registry || field || industryOnly || period !== '30');
  const clear = () => { setQuery(''); setRegistry(''); setField(''); setIndustryOnly(false); setPeriod('30'); reset(); };
  const toggle = (id: number) => setOpen(prev => { const n = new Set(prev); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  function exportCsv() {
    const q = (v: unknown) => `"${String(v ?? '').replaceAll('"', '""')}"`;
    const lines = filtered.flatMap(r => (r.diff.length ? r.diff : [{ label: kind === 'added' ? 'New trial' : '', before: '', after: '' }])
      .map(d => [fmtIST(r.h.detected_at), r.h.registry_id, r.h.registry, r.h.title, r.h.sponsor, d.label, d.before, d.after].map(q).join(',')));
    const head = ['Detected (IST)', 'Trial ID', 'Registry', 'Title', 'Sponsor', 'Field', 'Before', 'After'].map(q).join(',');
    const blob = new Blob(['﻿' + [head, ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = kind === 'updated' ? 'trial_changes.csv' : 'new_trials.csv'; a.click(); URL.revokeObjectURL(a.href);
  }
  function exportXlsx() {
    const rows = filtered.flatMap(r => (r.diff.length ? r.diff : [{ label: kind === 'added' ? 'New trial' : '', before: '', after: '' }])
      .map(d => [fmtIST(r.h.detected_at), r.h.registry_id, r.h.registry, r.h.title, r.h.sponsor, d.label, String(d.before ?? ''), String(d.after ?? '')]));
    downloadXlsx(kind === 'updated' ? 'trial_changes' : 'new_trials', ['Detected (IST)', 'Trial ID', 'Registry', 'Title', 'Sponsor', 'Field', 'Before', 'After'], rows, 'Changes');
  }

  let lastDay = '';
  const busy = loading || history === null;
  const num = (n: number) => (busy ? '–' : n.toLocaleString('en-IN'));
  return <>
    <TopBar active="changes" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Change history</h2>
        <p>Every night at 12:00 AM India time, the tracker compares every trial with ClinicalTrials.gov, CTIS, EudraCT, ISRCTN (UK), ANZCTR (Australia/NZ) and IRCT (Iran). When a sponsor changes a record — status, dates, enrolment, design — the change appears here with the old and new value. Edits made by people on the drug pages are listed under <strong>Manual edits</strong>, with who made them.</p>
      </div>

      <section className="metrics">
        <Metric label="Changes in the last 7 days" value={num(inLast(changes, 7))} sub="Trials whose registry record changed" />
        <Metric label="Changes in the last 30 days" value={num(inLast(changes, 30))} sub={`${num(new Set(changes.map(r => r.h.registry_id)).size)} trials changed since tracking began`} />
        <Metric label="New trials found" value={num(added.length)} sub="Newly registered since each registry's first sync" />
        <Metric label="Trials watched" value={num(new Set(trials.map(t => t.group_id || t.registry_id)).size)} sub="Checked against the registries every night" />
      </section>

      {error && <div className="card note" style={{ marginBottom: 16 }}>{error}</div>}

      <section className="card">
        <div className="toolbar">
          <div className="segmented">
            <button className={kind === 'updated' ? 'on' : ''} onClick={() => { setKind('updated'); reset(); }}>Changes</button>
            <button className={kind === 'added' ? 'on' : ''} onClick={() => { setKind('added'); reset(); }}>New trials</button>
            <button className={kind === 'manual' ? 'on' : ''} onClick={() => setKind('manual')}>Manual edits</button>
          </div>
          {kind !== 'manual' && <>
          <label className="search"><SearchIcon /><input className="field" placeholder="Search by trial, trial ID or sponsor" value={query} onChange={e => { setQuery(e.target.value); reset(); }} /></label>
          <select className="field" value={period} onChange={e => { setPeriod(e.target.value); reset(); }} aria-label="Period">
            {PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <select className="field" value={registry} onChange={e => { setRegistry(e.target.value); reset(); }} aria-label="Registry">
            <option value="">All registries</option>{registries.map(r => <option key={r}>{r}</option>)}
          </select>
          {kind === 'updated' && <select className="field" value={field} onChange={e => { setField(e.target.value); reset(); }} aria-label="Changed field" style={{ maxWidth: 240 }}>
            <option value="">Any field</option>{fields.map(([l, n]) => <option key={l} value={l}>{l} ({n})</option>)}
          </select>}
          <label className="check"><input type="checkbox" checked={industryOnly} onChange={e => { setIndustryOnly(e.target.checked); reset(); }} /> Industry only</label>
          </>}
        </div>
        {kind === 'manual' ? <ManualEdits drugs={drugs} /> : <>
        <div className="resultline">
          <span>{busy ? 'Loading change history…' : `${filtered.length.toLocaleString('en-IN')} ${kind === 'updated' ? 'change' : 'new trial'}${filtered.length === 1 ? '' : 's'}`}
            {filtersOn && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={clear}>Clear filters</button>}</span>
          <span style={{ display: 'inline-flex', gap: 8 }}><button className="btn" onClick={exportXlsx} disabled={!filtered.length}><DownloadIcon /> Export Excel</button>
          <button className="btn ghost" onClick={exportCsv} disabled={!filtered.length}>CSV</button></span>
        </div>

        <div className="changes">
          {pageRows.map(r => {
            const day = dayKey(r.h.detected_at);
            const header = day !== lastDay ? <div key={`d-${day}-${r.h.id}`} className="change-day">{day}</div> : null;
            lastDay = day;
            const isOpen = open.has(r.h.id);
            return [header, <article key={r.h.id} className="change-card">
              <div className="change-main">
                <div className="change-top">
                  <span className="hero-id mono">{r.h.registry_id}</span>
                  <span className="tag plain">{r.h.registry}</span>
                  {sponsorGroup(r.trial?.sponsor_type || '') === 'industry' && <span className="tag">Industry</span>}
                  <span className="t-meta" style={{ margin: 0 }}>{fmtIST(r.h.detected_at).split(',').pop()} IST{r.h.source_last_updated ? ` · registry updated ${fmtDate(r.h.source_last_updated)}` : ''}</span>
                </div>
                <Link href={trialHref(r.h.registry_id)} className="change-title">{r.h.title || r.h.registry_id}</Link>
                <div className="t-meta">{r.h.sponsor || '—'}</div>
                {kind === 'updated' ? <div className="tl-summary" style={{ marginTop: 8 }}>{changeSummary(r.h, r.diff)}</div>
                  : <div className="change-fields"><span className="chip">New trial added to the tracker</span></div>}
                {isOpen && r.diff.length > 0 && <div style={{ marginTop: 12 }}><ChangeDetails diff={r.diff} limit={12} /></div>}
              </div>
              <div className="change-actions">
                {kind === 'updated' && <button className="btn" onClick={() => toggle(r.h.id)}>{isOpen ? 'Hide changes' : `Show ${r.diff.length} change${r.diff.length === 1 ? '' : 's'}`}</button>}
                <Link className="btn ghost" href={trialHistoryHref(r.h.registry_id)} style={{ textDecoration: 'none' }}>Full history →</Link>
              </div>
            </article>];
          })}
          {!busy && !pageRows.length && <div className="empty"><strong>{kind === 'updated' ? 'No changes in this view' : 'No new trials in this view'}</strong>Try a longer period or <a href="#" onClick={e => { e.preventDefault(); clear(); }}>clear the filters</a>.</div>}
        </div>
        <Pager page={page} total={filtered.length} onChange={setPage} />
        </>}
      </section>
      <footer className="footer">Only real registry changes are listed under Changes: nightly refreshes where nothing in the record changed, and one-off changes caused by upgrades to the tracker's own reader, are left out.</footer>
    </main>
  </>;
}
