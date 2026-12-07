'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { DrugChips, trialHref } from './components/TrialDetail';
import { DownloadIcon, Metric, Pager, SearchIcon, StatusPill, TopBar } from './components/ui';
import { ACTIVE_STATUSES, PAGE_SIZE, changedLabels, downloadCsv, fmtDate, fmtIST, humanize, phaseLabel, sponsorGroup, sponsorTypeLabel, str, useDataset, useHistory } from './lib/data';

export default function TrialsPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const [view, setView] = useState<'trials' | 'history'>('trials');
  const history = useHistory(view === 'history');

  const [query, setQuery] = useState('');
  const [registry, setRegistry] = useState('');
  const [sponsorType, setSponsorType] = useState('');
  const [status, setStatus] = useState('');
  const [phase, setPhase] = useState('');
  const [sponsor, setSponsor] = useState('');
  const [drug, setDrug] = useState('');
  const [page, setPage] = useState(0);
  const [historyKind, setHistoryKind] = useState<'updated' | 'added'>('updated');
  const [historyPage, setHistoryPage] = useState(0);
  const router = useRouter();

  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const drugNames = useMemo(() => new Map(drugs.map(d => [d.id, d.name])), [drugs]);

  // Old links (#NCT01234567) now open the full trial page.
  useEffect(() => {
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (/^NCT\d+$/.test(id)) router.replace(trialHref(id));
  }, [router]);
  const openTrial = (id: string, section?: string) => router.push(trialHref(id, section));
  function resetFilters() { setQuery(''); setRegistry(''); setSponsorType(''); setStatus(''); setPhase(''); setSponsor(''); setDrug(''); setPage(0); }

  const registries = useMemo(() => [...new Set(trials.map(t => t.registry).filter(Boolean))].sort(), [trials]);
  const sponsors = useMemo(() => [...new Set(trials.map(t => t.sponsor).filter(Boolean))].sort((a, b) => a.localeCompare(b)), [trials]);
  const statuses = useMemo(() => [...new Set(trials.map(t => t.status).filter(Boolean))].sort(), [trials]);
  const phases = useMemo(() => [...new Set(trials.flatMap(t => t.phase || []))].sort(), [trials]);
  const drugOptions = useMemo(() => [...drugs].sort((a, b) => a.name.localeCompare(b.name)), [drugs]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return trials.filter(t => {
      if (registry && t.registry !== registry) return false;
      if (sponsorType && sponsorGroup(t.sponsor_type) !== sponsorType) return false;
      if (status && t.status !== status) return false;
      if (phase && !t.phase.includes(phase)) return false;
      if (sponsor && t.sponsor !== sponsor) return false;
      if (drug && !(t.drug_ids || []).includes(drug)) return false;
      if (!q) return true;
      return [t.registry_id, t.title, t.sponsor, ...t.conditions, ...t.interventions.map(i => str(i.name)), ...(t.drug_ids || []).map(id => drugNames.get(id) || '')].join(' ').toLowerCase().includes(q);
    });
  }, [trials, query, registry, sponsorType, status, phase, sponsor, drug, drugNames]);
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const filtersOn = Boolean(query || registry || sponsorType || status || phase || sponsor || drug);

  const updates = useMemo(() => (history || []).filter(h => h.change_type === 'updated'), [history]);
  const additions = useMemo(() => (history || []).filter(h => h.change_type !== 'updated'), [history]);
  const updateCount = metadata?.update_count ?? updates.length;
  const addedCount = metadata?.added_count ?? additions.length;
  const historyRows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = historyKind === 'updated' ? updates : additions;
    return q ? list.filter(h => `${h.registry_id} ${h.title} ${h.sponsor}`.toLowerCase().includes(q)) : list;
  }, [historyKind, updates, additions, query]);
  const historyPageRows = historyRows.slice(historyPage * PAGE_SIZE, (historyPage + 1) * PAGE_SIZE);

  const industryCount = trials.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const activeCount = trials.filter(t => ACTIVE_STATUSES.includes(t.status)).length;
  const num = (n: number) => (loading ? '–' : n.toLocaleString('en-IN'));

  return <>
    <TopBar active="trials" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />

    <main className="wrap">
      <section className="metrics">
        <Metric label="Trials tracked" value={num(trials.length)} sub="USA, CTIS & legacy EudraCT" />
        <Metric label="Industry-sponsored" value={num(industryCount)} sub={trials.length ? `${Math.round((industryCount / trials.length) * 100)}% of all trials` : ''} />
        <Metric label="Active trials" value={num(activeCount)} sub="Recruiting, upcoming or ongoing" />
        <Metric label="Drugs profiled" value={num(drugs.length)} sub={`${updateCount} trial change${updateCount === 1 ? '' : 's'} detected`} />
      </section>

      {error && <div className="card note" style={{ marginBottom: 16 }}>{error}</div>}

      <section className="card">
        <nav className="tabs">
          <button className={`tab ${view === 'trials' ? 'active' : ''}`} onClick={() => setView('trials')}>Trials <span className="count">{trials.length}</span></button>
          <button className={`tab ${view === 'history' ? 'active' : ''}`} onClick={() => setView('history')}>Update history <span className="count">{updateCount}</span></button>
        </nav>

        <div className="toolbar">
          <label className="search"><SearchIcon /><input className="field" placeholder={view === 'trials' ? 'Search by title, trial ID, sponsor, drug or condition' : 'Search by trial, trial ID or sponsor'} value={query} onChange={e => { setQuery(e.target.value); setPage(0); setHistoryPage(0); }} /></label>
          {view === 'trials' ? <>
            <select className="field" value={registry} onChange={e => { setRegistry(e.target.value); setPage(0); }} aria-label="Registry">
              <option value="">All registries</option>{registries.map(r => <option key={r} value={r}>{r}</option>)}
            </select>
            <select className="field" value={drug} onChange={e => { setDrug(e.target.value); setPage(0); }} aria-label="Drug" style={{ maxWidth: 200 }}>
              <option value="">All drugs</option>{drugOptions.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <select className="field" value={sponsorType} onChange={e => { setSponsorType(e.target.value); setPage(0); }} aria-label="Sponsor type">
              <option value="">All sponsor types</option><option value="industry">Industry</option><option value="academic">Academic / other</option><option value="government">Government</option>
            </select>
            <select className="field" value={status} onChange={e => { setStatus(e.target.value); setPage(0); }} aria-label="Status">
              <option value="">Any status</option>{statuses.map(s => <option key={s} value={s}>{humanize(s)}</option>)}
            </select>
            <select className="field" value={phase} onChange={e => { setPhase(e.target.value); setPage(0); }} aria-label="Phase">
              <option value="">Any phase</option>{phases.map(p => <option key={p} value={p}>{phaseLabel([p])}</option>)}
            </select>
            <select className="field" value={sponsor} onChange={e => { setSponsor(e.target.value); setPage(0); }} aria-label="Sponsor" style={{ maxWidth: 200 }}>
              <option value="">All sponsors</option>{sponsors.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </> : <div className="segmented">
            <button className={historyKind === 'updated' ? 'on' : ''} onClick={() => { setHistoryKind('updated'); setHistoryPage(0); }}>Changes ({updateCount})</button>
            <button className={historyKind === 'added' ? 'on' : ''} onClick={() => { setHistoryKind('added'); setHistoryPage(0); }}>New trials ({addedCount})</button>
          </div>}
        </div>

        {view === 'trials' ? <>
          <div className="resultline">
            <span>{loading ? 'Loading trials…' : `${filtered.length.toLocaleString('en-IN')} trial${filtered.length === 1 ? '' : 's'}`}{filtersOn && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={resetFilters}>Clear filters</button>}</span>
            <button className="btn" onClick={() => downloadCsv(filtered, drugNames)} disabled={!filtered.length}><DownloadIcon /> Export CSV</button>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead><tr><th>Trial</th><th className="hide-md">Drugs</th><th className="hide-sm">Sponsor</th><th className="hide-md">Phase</th><th>Status</th><th className="hide-md">First posted</th></tr></thead>
              <tbody>
                {pageRows.map(t => <tr key={t.registry_id} onClick={() => openTrial(t.registry_id)}>
                  <td style={{ minWidth: 260 }}><Link href={trialHref(t.registry_id)} className="t-title rowlink" onClick={e => e.stopPropagation()}>{t.title || 'Untitled study'}</Link><div className="t-meta">{t.registry !== 'ClinicalTrials.gov' && <span className="tag plain" style={{ marginRight: 6 }}>{t.registry}</span>}<span className="mono">{t.registry_id}</span>{t.conditions.length > 0 && <> · {t.conditions.slice(0, 2).join(', ')}{t.conditions.length > 2 ? ` +${t.conditions.length - 2}` : ''}</>}</div></td>
                  <td className="hide-md" style={{ minWidth: 150, maxWidth: 230 }}>{(t.drug_ids || []).length ? <DrugChips ids={t.drug_ids || []} drugsById={drugsById} stop /> : <span className="t-meta">—</span>}</td>
                  <td className="hide-sm" style={{ minWidth: 160 }}><div>{t.sponsor || '—'}</div><div className="t-meta">{sponsorGroup(t.sponsor_type) === 'industry' ? <span className="tag">Industry</span> : sponsorTypeLabel(t.sponsor_type)}</div></td>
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
          {history === null ? <div className="empty">Loading update history…</div>
            : historyKind === 'updated' && !updates.length ? <div className="empty"><strong>No changes detected yet</strong>Every night the tracker compares each trial with ClinicalTrials.gov.<br />When a sponsor edits a trial (status, dates, enrolment…), the change shows up here with old and new values.</div> : <>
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
              {!historyPageRows.length && <div className="empty"><strong>Nothing found</strong>No history entries match this search.</div>}
            </div>
            <Pager page={historyPage} total={historyRows.length} onChange={setHistoryPage} />
          </>}
        </>}
      </section>

      <footer className="footer">Data from ClinicalTrials.gov, CTIS and the legacy EU Clinical Trials Register (EudraCT). Drug details from FDA labels via openFDA. Each trial links to its source record.</footer>
    </main>

  </>;
}
