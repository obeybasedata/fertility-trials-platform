'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo, useState } from 'react';
import { DrugProfile, StageBar } from '../components/DrugProfile';
import { DownloadIcon, SearchIcon, Section, TopBar } from '../components/ui';
import type { Drug, Trial } from '../lib/data';
import { BASE_PATH, PAGE_SIZE, drugHref, primaryOf, sponsorGroup, str, useDataset, usePersistentState } from '../lib/data';
import { approvalsOf, defaultClassification, hiddenKeys, isActive, isRecruiting, milestonesOf, nextMilestone, resolveField, STAGES, stageOf } from '../lib/drugmeta';
import type { MilestoneRow } from '../lib/drugmeta';
import { useEditing, valueText } from '../lib/editing';
import { downloadXlsx } from '../lib/xlsx';

export default function DrugsPage() {
  return <Suspense fallback={null}><DrugsInner /></Suspense>;
}

function DrugsInner() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const params = useSearchParams();
  const drugId = params.get('id');
  const trialsById = useMemo(() => new Map(trials.map(t => [t.registry_id, t])), [trials]);
  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const drug = drugId ? drugsById.get(drugId) || null : null;

  return <>
    <TopBar active="drugs" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      {error && <div className="card note" style={{ margin: '24px 0' }}>{error}</div>}
      {drugId && !loading && !drug && <div className="card empty" style={{ marginTop: 24 }}><strong>Drug not found</strong><Link href="/drugs/">Back to all drugs</Link></div>}
      {drug ? <DrugProfile key={drug.id} drug={drug} trialsById={trialsById} drugsById={drugsById} />
        : !drugId && <DrugList drugs={drugs} trialsById={trialsById} loading={loading} />}
      <footer className="footer">Trial counts from ClinicalTrials.gov, CTIS, the EU Clinical Trials Register, ISRCTN, ANZCTR and IRCT. Automatic drug facts from US FDA labels (openFDA), Drugs@FDA and ChEMBL; researched facts link to their sources (EMA, FDA, publications). Not medical advice.</footer>
    </main>
  </>;
}

/* ============================== List (pipeline) ============================== */
type Row = {
  d: Drug; total: number; active: number; recruiting: number; industry: number; latest: string;
  stage: ReturnType<typeof stageOf>; approvals: ReturnType<typeof approvalsOf>; regStatus: string; company: string;
  next?: MilestoneRow; milestones: MilestoneRow[]; classification: string;
};

function csvCell(v: unknown): string { const s = String(v ?? ''); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; }

function DrugList({ drugs, trialsById, loading }: { drugs: Drug[]; trialsById: Map<string, Trial>; loading: boolean }) {
  const router = useRouter();
  const ed = useEditing();
  const [query, setQuery] = usePersistentState('drugs.query', '');
  const [cls, setCls] = usePersistentState('drugs.cls', '');
  const [reg, setReg] = usePersistentState('drugs.reg', '');
  const [stageF, setStageF] = usePersistentState('drugs.stageF', '');
  const [sort, setSort] = usePersistentState<'trials' | 'advanced' | 'active' | 'name'>('drugs.sort', 'trials');
  const [hideGeneric, setHideGeneric] = usePersistentState('drugs.hideGeneric', true);
  const [view, setView] = usePersistentState<'cards' | 'table'>('drugs.view', 'cards');
  const [page, setPage] = usePersistentState('drugs.page', 0);
  const changeView = (v: 'cards' | 'table') => { setView(v); setPage(0); };

  const rows: Row[] = useMemo(() => drugs.map(d => {
    const ts = [...new Map(d.trial_ids.map(id => trialsById.get(id)).filter((t): t is Trial => Boolean(t)).map(t => primaryOf(trialsById, t)).map(t => [t.registry_id, t])).values()];
    const latestEdit = (f: string) => ed.latest(d.id, f);
    const f = (k: string) => resolveField(d, k, latestEdit(k));
    const approvedV = f('approved').value;
    const milestones = milestonesOf(d, ed.itemsFor(d.id, 'milestone'), hiddenKeys(ed.editsFor(d.id)));
    return {
      d, total: ts.length, active: ts.filter(isActive).length, recruiting: ts.filter(isRecruiting).length,
      industry: ts.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length,
      latest: ts.map(t => t.first_posted || '').sort().pop() || '',
      stage: stageOf(d, ts, f('phase').value, approvedV), approvals: approvalsOf(d, approvedV),
      regStatus: str(f('regulatory_status').value), company: valueText(f('company').value),
      milestones, next: nextMilestone(milestones),
      classification: str(latestEdit('classification')?.value) || defaultClassification(d),
    };
  }), [drugs, trialsById, ed]);
  const classes = useMemo(() => [...new Set(drugs.map(d => d.cls).filter(Boolean))].sort(), [drugs]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = rows.filter(r => (!cls || r.d.cls === cls)
      && (!hideGeneric || r.classification === 'drug')
      && (!reg || (reg === 'us' ? r.approvals.us : reg === 'eu' ? r.approvals.eu : reg === 'any' ? r.stage.index === 3 : r.stage.index < 3))
      && (!stageF || (stageF === 'none' ? r.stage.index < 0 : String(r.stage.index) === stageF))
      && (!q || [r.d.name, r.d.cls, r.company, ...r.d.names_seen, ...(r.d.fda?.brand_names || [])].join(' ').toLowerCase().includes(q)));
    const by = { trials: (r: Row) => r.total, active: (r: Row) => r.active, advanced: (r: Row) => r.stage.index * 10000 + r.total, name: () => 0 };
    return list.sort((a, b) => (sort === 'name' ? a.d.name.localeCompare(b.d.name) : by[sort](b) - by[sort](a) || a.d.name.localeCompare(b.d.name)));
  }, [rows, query, cls, reg, stageF, sort, hideGeneric]);
  const perPage = view === 'cards' ? 24 : PAGE_SIZE;
  const pageRows = filtered.slice(page * perPage, (page + 1) * perPage);
  useEffect(() => { if (drugs.length && page > 0 && page * perPage >= filtered.length) setPage(0); }, [drugs.length, page, perPage, filtered.length, setPage]);
  const reset = () => setPage(0);

  const allMilestones = rows.filter(r => r.classification === 'drug').flatMap(r => r.milestones.map(m => ({ m, d: r.d })));
  const upcoming = allMilestones.filter(x => x.m.upcoming).sort((a, b) => (a.m.date || '').localeCompare(b.m.date || '')).slice(0, 5);
  const strip = upcoming.length ? upcoming : allMilestones.filter(x => !x.m.upcoming).sort((a, b) => (b.m.date || '').localeCompare(a.m.date || '')).slice(0, 5);
  const stageCounts = STAGES.map((s, i) => ({ s, n: rows.filter(r => r.classification === 'drug' && r.stage.index === i).length }));

  function exportCsv() {
    const head = ['Drug', 'Class', 'Development stage', 'Approved', 'Regulatory status', 'Company', 'Next milestone', 'Trials', 'Active trials', 'Recruiting', 'Industry trials', 'Profile'];
    const lines = filtered.map(r => [r.d.name, r.d.cls, r.stage.label, r.approvals.text || 'No', r.regStatus, r.company, r.next ? `${r.next.label}: ${r.next.title}` : '', r.total, r.active, r.recruiting, r.industry, `${location.origin}${BASE_PATH}${drugHref(r.d.id)}`].map(csvCell).join(','));
    const blob = new Blob(['﻿' + [head.join(','), ...lines].join('\n')], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'fertility_drug_pipeline.csv'; a.click(); URL.revokeObjectURL(a.href);
  }
  function exportXlsx() {
    downloadXlsx('fertility_drug_pipeline', ['Drug', 'Class', 'Development stage', 'Approved', 'Regulatory status', 'Company', 'Next milestone', 'Trials', 'Active trials', 'Recruiting', 'Industry trials', 'Profile'],
      filtered.map(r => [r.d.name, r.d.cls, r.stage.label, r.approvals.text || 'No', r.regStatus, r.company, r.next ? `${r.next.label}: ${r.next.title}` : '', r.total, r.active, r.recruiting, r.industry, `${location.origin}${BASE_PATH}${drugHref(r.d.id)}`]), 'Drugs');
  }

  return <>
    <div className="page-head">
      <h2>Drug pipeline</h2>
      <p>Every drug studied in the tracked fertility trials, with its development stage, regulatory status and milestones. Brand names and spelling variants are grouped into one profile.</p>
    </div>

    <section className="metrics">
      {stageCounts.map(({ s, n }, i) => <button key={s} className={`metric as-btn ${stageF === String(i) ? 'on' : ''}`} onClick={() => { setStageF(stageF === String(i) ? '' : String(i)); reset(); }}>
        <div className="label">{s === 'Approved' ? 'Approved / marketed' : `Highest stage: ${s}`}</div><div className="value">{n}</div><div className="sub">named drugs · click to filter</div>
      </button>)}
    </section>

    {strip.length > 0 && <section className="card pad" style={{ marginBottom: 16 }}>
      <Section title={upcoming.length ? 'Upcoming milestones' : 'Recent milestones'} aside={!upcoming.length ? <span className="t-meta">No upcoming milestones recorded yet{ed.configured ? ' — editors can add them on a drug profile' : ''}</span> : undefined}>
        <div className="mstrip">{strip.map(({ m, d }) => <Link key={d.id + m.key} href={drugHref(d.id)} className="mcard">
          <div className="m-when">{m.label}</div><div className="m-drug">{d.name}</div><div className="t-meta">{m.title}</div>
          <div className="m-meta"><span className="tag plain">{m.type}</span>{m.region && <span className="tag plain">{m.region}</span>}</div>
        </Link>)}</div>
      </Section>
    </section>}

    <section className="card">
      <div className="toolbar">
        <label className="search"><SearchIcon /><input className="field" placeholder="Search drug, brand, company or class" value={query} onChange={e => { setQuery(e.target.value); reset(); }} /></label>
        <select className="field" value={reg} onChange={e => { setReg(e.target.value); reset(); }} aria-label="Regulatory status">
          <option value="">Any regulatory status</option><option value="any">Approved (anywhere)</option><option value="us">Approved in the US</option><option value="eu">Approved in the EU</option><option value="no">Not approved / unknown</option>
        </select>
        <select className="field" value={stageF} onChange={e => { setStageF(e.target.value); reset(); }} aria-label="Development stage">
          <option value="">Any stage</option>{STAGES.map((s, i) => <option key={s} value={String(i)}>{s}</option>)}<option value="none">Phase not stated</option>
        </select>
        <select className="field" value={cls} onChange={e => { setCls(e.target.value); reset(); }} aria-label="Drug class" style={{ maxWidth: 220 }}>
          <option value="">All drug classes</option>{classes.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="field" value={sort} onChange={e => setSort(e.target.value as typeof sort)} aria-label="Sort">
          <option value="trials">Most trials</option><option value="advanced">Most advanced</option><option value="active">Most active trials</option><option value="name">A–Z</option>
        </select>
      </div>
      <div className="resultline">
        <span>{loading ? 'Loading drugs…' : `${filtered.length} drug${filtered.length === 1 ? '' : 's'}`}
          {(query || cls || reg || stageF) && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={() => { setQuery(''); setCls(''); setReg(''); setStageF(''); setPage(0); }}>Clear filters</button>}</span>
        <span style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <label className="check"><input type="checkbox" checked={hideGeneric} onChange={e => { setHideGeneric(e.target.checked); reset(); }} /> Named drugs only</label>
          <div className="segmented"><button className={view === 'cards' ? 'on' : ''} onClick={() => changeView('cards')}>Cards</button><button className={view === 'table' ? 'on' : ''} onClick={() => changeView('table')}>Table</button></div>
          <button className="btn" onClick={exportXlsx}><DownloadIcon /> Export Excel</button>
          <button className="btn ghost" onClick={exportCsv}>CSV</button>
        </span>
      </div>
      {view === 'cards' ? <div className="dcards">
        {pageRows.map(r => <Link key={r.d.id} href={drugHref(r.d.id)} className="dcard">
          <div className="dcard-head"><div><div className="t-title">{r.d.name}</div><div className="t-meta">{r.d.cls || 'Class not classified'}{r.company ? ` · ${r.company}` : ''}</div></div>{r.d.research && <span className="origin research" title="Has researched profile fields">Researched</span>}</div>
          <StageBar index={r.stage.index} label={r.stage.label} />
          <div className="dcard-reg">{r.approvals.text || (r.stage.index === 3 ? (r.stage.fromTrials ? 'Marketed (Phase 4 trials)' : 'Approved / marketed') : r.stage.index >= 0 ? `In development · ${r.stage.label}` : 'Stage not stated')}</div>
          <div className="dcard-next">{r.next ? <><span className="pill blue">Next</span> {r.next.label} — {r.next.title}</> : r.milestones.length ? <span className="t-meta">Latest: {r.milestones[r.milestones.length - 1].label} — {r.milestones[r.milestones.length - 1].title}</span> : <span className="t-meta">No milestones recorded</span>}</div>
          <div className="dcard-stats"><span><strong>{r.total}</strong> trials</span><span><strong>{r.active}</strong> active</span><span><strong>{r.industry}</strong> industry</span></div>
        </Link>)}
      </div> : <div style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead><tr><th>Drug</th><th>Stage</th><th className="hide-md">Regulatory status</th><th className="hide-md">Next milestone</th><th className="num">Trials</th><th className="num hide-sm">Active</th><th className="num hide-sm">Industry</th></tr></thead>
          <tbody>
            {pageRows.map(r => <tr key={r.d.id} onClick={() => router.push(drugHref(r.d.id))}>
              <td><div className="t-title"><Link href={drugHref(r.d.id)} onClick={e => e.stopPropagation()} style={{ color: 'var(--text)' }}>{r.d.name}</Link></div><div className="t-meta">{r.d.cls || 'Class not classified'}</div></td>
              <td style={{ minWidth: 170 }}><StageBar index={r.stage.index} label={r.stage.label} /></td>
              <td className="hide-md" style={{ maxWidth: 300 }}><div>{r.approvals.text || '—'}</div>{r.regStatus && <div className="t-meta clamp2">{r.regStatus}</div>}</td>
              <td className="hide-md" style={{ maxWidth: 240 }}>{r.next ? <><strong>{r.next.label}</strong><div className="t-meta">{r.next.title}</div></> : <span className="t-meta">—</span>}</td>
              <td className="num"><strong>{r.total}</strong></td>
              <td className="num hide-sm">{r.active}</td>
              <td className="num hide-sm">{r.industry}</td>
            </tr>)}
          </tbody>
        </table>
      </div>}
      {!loading && !pageRows.length && <div className="empty"><strong>No drugs match</strong>Try a different search or filter.</div>}
      <div className="pager-wrap"><PagerN page={page} total={filtered.length} per={perPage} onChange={setPage} /></div>
    </section>
  </>;
}

function PagerN({ page, total, per, onChange }: { page: number; total: number; per: number; onChange: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / per));
  if (pages <= 1) return null;
  return <div className="pager"><span>Page {page + 1} of {pages}</span><div className="btns">
    <button className="btn" disabled={page === 0} onClick={() => onChange(page - 1)}>Previous</button>
    <button className="btn" disabled={page >= pages - 1} onClick={() => onChange(page + 1)}>Next</button>
  </div></div>;
}
