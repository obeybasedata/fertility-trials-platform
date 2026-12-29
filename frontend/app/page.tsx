'use client';

import { FollowButton } from './components/Editing';
import { downloadXlsx } from './lib/xlsx';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { DrugChips, trialHref } from './components/TrialDetail';
import { DownloadIcon, FilterIcon, Metric, Pager, RegistryIds, SearchIcon, SkeletonRows, StatusPill, TopBar } from './components/ui';
import { ProgrammeTable } from './components/Programmes';
import { ACTIVE_STATUSES, PAGE_SIZE, TRIAL_EXPORT_HEADERS, trialExportRows, downloadCsv, fmtDate, humanize, phaseLabel, sponsorGroup, sponsorTypeLabel, registrationsOf, str, uniqueTrials, useDataset, useNews, usePersistentState } from './lib/data';

export default function TrialsPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const news = useNews();
  const programmes = news?.programmes || [];
  const [view, setView] = usePersistentState<'trials' | 'programmes'>('trials.view', 'trials');

  const [query, setQuery] = usePersistentState('trials.query', '');
  const [registry, setRegistry] = usePersistentState('trials.registry', '');
  const [showRecords, setShowRecords] = usePersistentState('trials.showRecords', false); // false = one row per combined trial
  const [sponsorType, setSponsorType] = usePersistentState('trials.sponsorType', '');
  const [status, setStatus] = usePersistentState('trials.status', '');
  const [phase, setPhase] = usePersistentState('trials.phase', '');
  const [sponsor, setSponsor] = usePersistentState('trials.sponsor', '');
  const [drug, setDrug] = usePersistentState('trials.drug', '');
  const [page, setPage] = usePersistentState('trials.page', 0);
  const hiddenOn = [registry, sponsorType, sponsor].filter(Boolean).length;
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => { if (hiddenOn) setMoreOpen(true); }, [hiddenOn]);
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

  // Drugs of a combined trial = drugs found in any of its registry records.
  const groupDrugs = useMemo(() => {
    const m = new Map<string, string[]>();
    trials.forEach(t => { const g = t.group_id || t.registry_id; m.set(g, [...new Set([...(m.get(g) || []), ...(t.drug_ids || [])])]); });
    return m;
  }, [trials]);
  const drugsOf = (t: typeof trials[0]) => (showRecords ? t.drug_ids || [] : groupDrugs.get(t.group_id || t.registry_id) || t.drug_ids || []);
  const uniqueCount = useMemo(() => uniqueTrials(trials).length, [trials]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (showRecords ? trials : uniqueTrials(trials)).filter(t => {
      const regs = registrationsOf(t);
      if (registry && (showRecords ? t.registry !== registry : !regs.some(r => r.registry === registry && r.in_dataset))) return false;
      if (sponsorType && sponsorGroup(t.sponsor_type) !== sponsorType) return false;
      if (status && t.status !== status) return false;
      if (phase && !t.phase.includes(phase)) return false;
      if (sponsor && t.sponsor !== sponsor) return false;
      if (drug && !drugsOf(t).includes(drug)) return false;
      if (!q) return true;
      return [...regs.map(r => r.id), t.title, t.sponsor, ...t.conditions, ...(t.inclusion_indications || []).map(x => x.term), ...t.interventions.map(i => str(i.name)), ...drugsOf(t).map(id => drugNames.get(id) || '')].join(' ').toLowerCase().includes(q);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trials, query, registry, sponsorType, status, phase, sponsor, drug, drugNames, showRecords, groupDrugs]);
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  // A remembered page can be past the end once the data or filters change: go back to page 1.
  useEffect(() => { if (trials.length && page > 0 && page * PAGE_SIZE >= filtered.length) setPage(0); }, [trials.length, page, filtered.length, setPage]);
  const filtersOn = Boolean(query || registry || sponsorType || status || phase || sponsor || drug);
  // A saved search stores these filters; the watchlist puts them back and the weekly digest lists new matching trials.
  const searchSpec = Object.fromEntries(Object.entries({ query, registry, sponsorType, status, phase, sponsor, drug }).filter(([, v]) => v)) as Record<string, string>;
  const searchLabel = [query && `“${query}”`, drug && (drugNames.get(drug) || drug), sponsor, phase && phaseLabel([phase]), status && humanize(status), sponsorType && sponsorTypeLabel(sponsorType), registry].filter(Boolean).join(' · ') || 'Saved search';

  const industryCount = uniqueTrials(trials).filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const activeCount = uniqueTrials(trials).filter(t => ACTIVE_STATUSES.includes(t.status)).length;
  const multiRegistry = uniqueTrials(trials).filter(t => registrationsOf(t).filter(r => r.in_dataset).length > 1).length;
  const num = (n: number) => (loading ? '–' : n.toLocaleString('en-IN'));

  return <>
    <TopBar active="trials" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />

    <main className="wrap">
      <div className="page-head home-head">
        <h2>Infertility drug trials, worldwide</h2>
        <p>Every registered drug and biologic trial in infertility since 2015, combined across six registries, linked to the drugs and companies behind them, and updated every night.</p>
      </div>
      <section className="metrics">
        <Metric label="Unique trials" value={num(uniqueCount)} sub={`${trials.length.toLocaleString('en-IN')} registry records · ${multiRegistry} in several registries`} />
        <Metric label="Industry-sponsored" value={num(industryCount)} sub={uniqueCount ? `${Math.round((industryCount / uniqueCount) * 100)}% of unique trials` : ''} />
        <Metric label="Active trials" value={num(activeCount)} sub="Recruiting, upcoming or ongoing" />
        <Metric label="Drugs profiled" value={num(drugs.length)} sub={<Link href="/changes/">See what changed in the registries →</Link>} />
      </section>

      {error && <div className="card note" style={{ marginBottom: 16 }}>{error}</div>}

      <div className="view-switch" role="tablist" aria-label="What to list" style={{ marginBottom: 12 }}>
        <button type="button" role="tab" aria-selected={view === 'trials'} className={view === 'trials' ? 'on' : ''} onClick={() => setView('trials')}>Registry trials{uniqueCount ? ` (${uniqueCount.toLocaleString('en-IN')})` : ''}</button>
        <button type="button" role="tab" aria-selected={view === 'programmes'} className={view === 'programmes' ? 'on' : ''} onClick={() => setView('programmes')}>Company-reported programmes{programmes.length ? ` (${programmes.length})` : ''}</button>
      </div>

      {view === 'programmes' && <section className="card pad">
        <p className="prog-intro">Development programmes as companies describe them in press releases and investor decks, including work that is in no trial registry. Where the company does not name the drug, the programme is shown as “Undisclosed class – company”. Click a programme to see the sentences it comes from.</p>
        {news === undefined ? <div className="loading-card"><span className="spinner" />Loading…</div> : <ProgrammeTable programmes={programmes} />}
      </section>}

      {view === 'trials' && <section className="card">

        <div className="toolbar">
          <label className="search"><SearchIcon /><input className="field" placeholder="Search by title, trial ID, sponsor, drug or condition" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
          <select className="field" value={drug} onChange={e => { setDrug(e.target.value); setPage(0); }} aria-label="Drug" style={{ maxWidth: 200 }}>
            <option value="">All drugs</option>{drugOptions.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <select className="field" value={status} onChange={e => { setStatus(e.target.value); setPage(0); }} aria-label="Status">
            <option value="">Any status</option>{statuses.map(s => <option key={s} value={s}>{humanize(s)}</option>)}
          </select>
          <select className="field" value={phase} onChange={e => { setPhase(e.target.value); setPage(0); }} aria-label="Phase">
            <option value="">Any phase</option>{phases.map(p => <option key={p} value={p}>{phaseLabel([p])}</option>)}
          </select>
          <button type="button" className={`btn ghost more-filters ${moreOpen ? 'on' : ''}`} aria-expanded={moreOpen} onClick={() => setMoreOpen(o => !o)}>
            <FilterIcon /> More filters{hiddenOn ? <span className="count-badge">{hiddenOn}</span> : null}
          </button>
          {moreOpen && <div className="toolbar-more">
            <select className="field" value={registry} onChange={e => { setRegistry(e.target.value); setPage(0); }} aria-label="Registry">
              <option value="">All registries</option>{registries.map(r => <option key={r} value={r}>{r}</option>)}
            </select>
            <select className="field" value={sponsorType} onChange={e => { setSponsorType(e.target.value); setPage(0); }} aria-label="Sponsor type">
              <option value="">All sponsor types</option><option value="industry">Industry</option><option value="academic">Academic / other</option><option value="government">Government</option>
            </select>
            <select className="field" value={sponsor} onChange={e => { setSponsor(e.target.value); setPage(0); }} aria-label="Sponsor" style={{ maxWidth: 240 }}>
              <option value="">All sponsors</option>{sponsors.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>}
        </div>

        <>
          <div className="resultline">
            <span>{loading ? 'Loading trials…' : `${filtered.length.toLocaleString('en-IN')} ${showRecords ? 'registry record' : 'trial'}${filtered.length === 1 ? '' : 's'}`}{filtersOn && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={resetFilters}>Clear filters</button>}
              <label className="check" style={{ marginLeft: 12 }} title="By default a trial registered in several registries is shown once, with all its IDs"><input type="checkbox" checked={showRecords} onChange={e => { setShowRecords(e.target.checked); setPage(0); }} /> Show each registry record separately</label></span>
            <span style={{ display: 'inline-flex', gap: 8 }}>
              {filtersOn && <FollowButton kind="search" target={JSON.stringify(searchSpec)} label={searchLabel} />}
              <button className="btn" onClick={() => downloadXlsx('fertility_trials', TRIAL_EXPORT_HEADERS, trialExportRows(filtered, drugNames), 'Trials')} disabled={!filtered.length}><DownloadIcon /> Export Excel</button>
              <button className="btn ghost" onClick={() => downloadCsv(filtered, drugNames)} disabled={!filtered.length}>CSV</button>
            </span>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead><tr><th>Trial</th><th className="hide-md">Drugs</th><th className="hide-sm">Sponsor</th><th className="hide-md">Phase</th><th>Status</th><th className="hide-md">First posted</th></tr></thead>
              <tbody>
                {loading && <SkeletonRows cols={6} />}
                {pageRows.map(t => <tr key={t.registry_id} onClick={() => openTrial(t.registry_id)}>
                  <td style={{ minWidth: 260 }}><Link href={trialHref(t.registry_id)} className="t-title rowlink" onClick={e => e.stopPropagation()}>{t.title || 'Untitled study'}</Link><div className="t-meta">{showRecords ? <>{t.registry !== 'ClinicalTrials.gov' && <span className="tag plain" style={{ marginRight: 6 }}>{t.registry}</span>}<span className="mono">{t.registry_id}</span></> : <RegistryIds trial={t} compact />}{t.conditions.length > 0 && <> · {t.conditions.slice(0, 2).join(', ')}{t.conditions.length > 2 ? ` +${t.conditions.length - 2}` : ''}</>}</div></td>
                  <td className="hide-md" style={{ minWidth: 150, maxWidth: 230 }}>{drugsOf(t).length ? <DrugChips ids={drugsOf(t)} drugsById={drugsById} stop max={3} /> : <span className="t-meta">—</span>}</td>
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
        </>
      </section>}

      <footer className="footer">Data from ClinicalTrials.gov, CTIS, the legacy EU Clinical Trials Register (EudraCT), ISRCTN (UK), ANZCTR (Australia/NZ) and IRCT (Iran); text not in English is translated automatically. Drug details from FDA labels via openFDA. Each trial links to its source record.</footer>
    </main>

  </>;
}
