'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { trialHref } from '../components/TrialDetail';
import { Metric, TopBar } from '../components/ui';
import { downloadXlsx } from '../lib/xlsx';
import type { Drug, Trial } from '../lib/data';
import { drugHref, fmtDate, sponsorGroup, useDataset, useNews, usePersistentState } from '../lib/data';

type Event = { key: string; date: string; month: string; event: string; trialId?: string; title: string; sponsor: string; industry: boolean; drugIds: string[]; estimated: boolean; source: string; href?: string; external?: boolean };
const MONTHS = 24;
const monthLabel = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString('en-GB', { month: 'short', year: '2-digit', timeZone: 'UTC' });

/** Highest stage of each drug: Approved (US/EU), else the highest phase among its tracked trials. */
const STAGES = ['Phase 1', 'Phase 2', 'Phase 3', 'Phase 4 (marketed use)', 'Approved (US or EU)'] as const;
function stageOf(drug: Drug, trials: Trial[]): number {
  const ap = drug.approvals;
  if ((ap && (ap.us || ap.eu.some(m => m.status === 'Authorised'))) || String(drug.auto?.approved?.value || '').startsWith('Yes')) return 4;
  const phases = trials.flatMap(t => t.phase).map(p => Number((p.match(/(\d)/) || [])[1] || 0));
  const top = Math.max(0, ...phases);
  return top >= 4 ? 3 : top - 1;
}

export default function CalendarPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const news = useNews();
  const [month, setMonth] = usePersistentState('calendar.month', '');
  const [industryOnly, setIndustryOnly] = usePersistentState('calendar.industry', false);
  const [drug, setDrug] = usePersistentState('calendar.drug', '');
  const [cls, setCls] = usePersistentState('pipeline.class', '');
  const [showAll, setShowAll] = useState(false);
  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const today = new Date().toISOString().slice(0, 10);

  const events: Event[] = useMemo(() => {
    const out: Event[] = [];
    (news?.registry_upcoming || []).forEach((u, i) => {
      const date = u.date.length === 7 ? `${u.date}-15` : u.date;
      out.push({ key: `r${i}`, date, month: u.date.slice(0, 7), event: u.event, trialId: u.trial_id, title: u.title || u.trial_id, sponsor: u.sponsor || '',
        industry: sponsorGroup(u.sponsor_type || '') === 'industry', drugIds: u.drug_ids || [], estimated: u.estimated, source: u.source, href: trialHref(u.trial_id) });
    });
    (news?.items || []).forEach(item => item.upcoming.filter(u => !u.past && u.by).forEach((u, i) => {
      out.push({ key: `n${item.id}${i}`, date: u.by, month: u.by.slice(0, 7), event: `Company: ${u.when}`, title: u.text, sponsor: item.company,
        industry: true, drugIds: item.drug_ids, estimated: true, source: 'Company announcement', href: item.url, external: true });
    }));
    drugs.forEach(d => (d.research?.milestones || []).filter(m => m.date && m.date >= today && (m.status === 'upcoming' || !m.status)).forEach((m, i) => {
      out.push({ key: `m${d.id}${i}`, date: m.date, month: m.date.slice(0, 7), event: `${m.type || 'Milestone'}${m.region ? ` · ${m.region}` : ''}`, title: m.title, sponsor: '',
        industry: true, drugIds: [d.id], estimated: true, source: m.source?.label || 'Researched milestone', href: drugHref(d.id) });
    }));
    return out.filter(e => e.date >= today).sort((a, b) => a.date.localeCompare(b.date));
  }, [news, drugs, today]);

  const months = useMemo(() => {
    const out: string[] = [];
    const d = new Date(); d.setUTCDate(1);
    for (let i = 0; i < MONTHS; i++) { out.push(d.toISOString().slice(0, 7)); d.setUTCMonth(d.getUTCMonth() + 1); }
    return out;
  }, []);
  const base = events.filter(e => (!industryOnly || e.industry) && (!drug || e.drugIds.includes(drug)));
  const counts = new Map(months.map(m => [m, base.filter(e => e.month === m).length]));
  const top = Math.max(1, ...counts.values());
  const shown = base.filter(e => !month || e.month === month);
  const drugOptions = useMemo(() => {
    const c = new Map<string, number>();
    events.forEach(e => e.drugIds.forEach(d => c.set(d, (c.get(d) || 0) + 1)));
    return [...c.entries()].filter(([id]) => drugsById.has(id) && !drugsById.get(id)!.generic).sort((a, b) => b[1] - a[1]);
  }, [events, drugsById]);

  // Pipeline board
  const trialsById = useMemo(() => new Map(trials.map(t => [t.registry_id, t])), [trials]);
  const classes = useMemo(() => [...new Set(drugs.filter(d => !d.generic && d.trial_ids.length).map(d => d.cls).filter(Boolean))].sort(), [drugs]);
  const board = useMemo(() => {
    const cols: Array<Array<{ drug: Drug; n: number }>> = STAGES.map(() => []);
    drugs.filter(d => !d.generic && !d.uncatalogued && d.trial_ids.length && (!cls || d.cls === cls)).forEach(d => {
      const ts = d.trial_ids.map(id => trialsById.get(id)).filter(Boolean) as Trial[];
      const s = stageOf(d, ts);
      if (s >= 0) cols[s].push({ drug: d, n: new Set(ts.map(t => t.group_id || t.registry_id)).size });
    });
    cols.forEach(c => c.sort((a, b) => b.n - a.n));
    return cols;
  }, [drugs, trialsById, cls]);

  const exportXlsx = () => downloadXlsx('readout_calendar', ['Date', 'Event', 'Trial', 'Title', 'Sponsor', 'Drugs', 'Estimated', 'Source'],
    shown.map(e => [e.date, e.event, e.trialId || '', e.title, e.sponsor, e.drugIds.map(d => drugsById.get(d)?.name || d).join('; '), e.estimated ? 'Yes' : 'No', e.source]), 'Calendar');

  return <>
    <TopBar active="calendar" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Readout calendar & pipeline</h2>
        <p>When results are due: primary-completion and study-completion dates from the registries, dates companies have announced, and researched milestones. Below, every profiled drug placed at its furthest stage.</p>
      </div>
      <section className="metrics">
        <Metric label="Readouts in the next 6 months" value={String(base.filter(e => e.month <= months[5]).length)} sub={industryOnly ? 'Industry trials only' : 'All sponsors'} />
        <Metric label="Primary completions ahead" value={String(base.filter(e => e.event.startsWith('Primary')).length)} sub="Main results expected" />
        <Metric label="Company-announced dates" value={String(base.filter(e => e.source === 'Company announcement').length)} sub="From press releases" />
        <Metric label="Drugs in Phase 3" value={String(board[2].length)} sub={`${board[4].length} approved in the US or EU`} />
      </section>

      <section className="card pad">
        <div className="toolbar" style={{ padding: 0, marginBottom: 12 }}>
          <select className="field" value={drug} onChange={e => { setDrug(e.target.value); setMonth(''); }} aria-label="Drug"><option value="">All drugs</option>{drugOptions.map(([id, n]) => <option key={id} value={id}>{drugsById.get(id)!.name} ({n})</option>)}</select>
          <label className="check"><input type="checkbox" checked={industryOnly} onChange={e => setIndustryOnly(e.target.checked)} /> Industry only</label>
          {month && <button className="btn ghost" onClick={() => setMonth('')}>Show all months</button>}
          <button className="btn" style={{ marginLeft: 'auto' }} onClick={exportXlsx} disabled={!shown.length}>Export Excel</button>
        </div>
        <div className="cols" role="table" aria-label="Readouts per month">
          <div className="cols-plot cal-plot">
            {months.map(m => { const v = counts.get(m) || 0; return <button type="button" className={`col cal-col${month === m ? ' on' : ''}`} key={m} title={`${monthLabel(m)}: ${v} date${v === 1 ? '' : 's'}`} onClick={() => setMonth(month === m ? '' : m)}>
              <div className="col-bar-wrap">{v > 0 && v === top && <span className="col-value">{v}</span>}<div className="col-bar" style={{ height: `${(v / top) * 100}%`, minHeight: v ? 3 : 0 }} /></div>
              <div className="col-label">{monthLabel(m)}</div>
            </button>; })}
          </div>
          <div className="t-meta" style={{ marginTop: 6 }}>Dates per month for the next {MONTHS} months. Click a month to list it.</div>
        </div>
        <div style={{ overflowX: 'auto', marginTop: 14 }}><table className="mini">
          <thead><tr><th>Date</th><th>What</th><th>Trial / announcement</th><th>Sponsor</th><th>Drugs</th></tr></thead>
          <tbody>{shown.slice(0, showAll ? 2000 : 60).map(e => <tr key={e.key}>
            <td className="nowrap">{fmtDate(e.date.slice(0, e.source.endsWith('record') && e.date.endsWith('-15') ? 7 : 10))}{e.estimated && <div className="t-meta">estimated</div>}</td>
            <td style={{ minWidth: 170 }}>{e.event}<div className="t-meta">{e.source}</div></td>
            <td>{e.href ? (e.external ? <a href={e.href} target="_blank" rel="noreferrer">{e.title.slice(0, 140)}</a> : <Link href={e.href}>{e.title.slice(0, 140)}</Link>) : e.title}{e.trialId && <div className="t-meta mono">{e.trialId}</div>}</td>
            <td>{e.sponsor || '—'}</td>
            <td>{e.drugIds.filter(d => drugsById.has(d)).slice(0, 3).map(d => <Link key={d} href={drugHref(d)} className="drug-chip">{drugsById.get(d)!.name}</Link>)}</td>
          </tr>)}</tbody></table></div>
        {shown.length > 60 && <button className="btn" style={{ marginTop: 10 }} onClick={() => setShowAll(v => !v)}>{showAll ? 'Show fewer' : `Show all ${shown.length} dates`}</button>}
        {!shown.length && <div className="empty">No dates in this view.</div>}
      </section>

      <section className="card pad" style={{ marginTop: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Pipeline</h3>
          <select className="field" value={cls} onChange={e => setCls(e.target.value)} aria-label="Drug class"><option value="">All drug classes</option>{classes.map(c => <option key={c}>{c}</option>)}</select>
          <span className="t-meta">Each drug sits at its furthest stage: approval (Drugs@FDA or EMA), otherwise the highest phase among its tracked fertility trials. Number = unique trials.</span>
        </div>
        <div className="pipeline">
          {STAGES.map((s, i) => <div className="pipe-col" key={s}>
            <div className="pipe-head">{s}<span>{board[i].length}</span></div>
            <div className="pipe-body">{board[i].slice(0, 40).map(({ drug: d, n }) => <Link key={d.id} href={drugHref(d.id)} className="pipe-card" title={d.cls}>
              <span>{d.name}</span><b>{n}</b></Link>)}
              {board[i].length > 40 && <div className="t-meta">+{board[i].length - 40} more</div>}
              {!board[i].length && <div className="t-meta">None</div>}</div>
          </div>)}
        </div>
      </section>
      <footer className="footer">Registry dates are the sponsors’ own estimates and often move; the trial’s change history shows when they did.</footer>
    </main>
  </>;
}
