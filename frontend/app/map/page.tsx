'use client';

import Link from 'next/link';
import { useMemo } from 'react';
import { PointsMap, useSites } from '../components/SitesMap';
import type { MapPoint } from '../components/SitesMap';
import { trialHref } from '../components/TrialDetail';
import { Metric, TopBar } from '../components/ui';
import { humanize, useDataset, usePersistentState } from '../lib/data';

const ACTIVE = new Set(['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION', 'ACTIVE_NOT_RECRUITING', 'ONGOING']);

export default function MapPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const sites = useSites();
  const [drug, setDrug] = usePersistentState('map.drug', '');
  const [country, setCountry] = usePersistentState('map.country', '');
  const [activeOnly, setActiveOnly] = usePersistentState('map.active', true);
  const byId = useMemo(() => new Map(trials.map(t => [t.registry_id, t])), [trials]);
  const rows = useMemo(() => Object.entries(sites?.trials || {}).map(([id, e]) => ({ id, e, t: byId.get(id) })).filter(r => r.t), [sites, byId]);
  const drugOptions = useMemo(() => {
    const c = new Map<string, number>();
    rows.forEach(r => (r.t!.drug_ids || []).forEach(d => c.set(d, (c.get(d) || 0) + 1)));
    const names = new Map(drugs.map(d => [d.id, d.name]));
    return [...c.entries()].filter(([id]) => names.has(id)).sort((a, b) => b[1] - a[1]).map(([id, n]) => [id, `${names.get(id)} (${n})`] as [string, string]);
  }, [rows, drugs]);
  const countries = useMemo(() => [...new Set(rows.flatMap(r => r.e.sites.map(s => s[2])).filter(Boolean))].sort(), [rows]);
  const shown = useMemo(() => rows.filter(r => (!activeOnly || ACTIVE.has(r.t!.status)) && (!drug || (r.t!.drug_ids || []).includes(drug))), [rows, activeOnly, drug]);
  const points: MapPoint[] = useMemo(() => shown.flatMap(r => r.e.sites.filter(s => !country || s[2] === country).map(s => ({
    lat: s[3], lon: s[4], label: r.t!.title.slice(0, 90), sub: `${r.id} · ${s[0]}, ${s[1]} · ${humanize(r.t!.status)}`, href: trialHref(r.id), tone: 'main' as const,
  }))), [shown, country]);
  const trialCount = new Set(points.map(p => p.href)).size;
  const busiest = (() => {
    const c = new Map<string, number>();
    shown.forEach(r => r.e.sites.forEach(s => { if (s[2] && (!country || s[2] === country)) c.set(s[2], (c.get(s[2]) || 0) + 1); }));
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  })();

  return <>
    <TopBar active="map" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Trial sites map</h2>
        <p>Every study site with published coordinates (ClinicalTrials.gov records). Click a dot to open the trial. On each trial page, the same map lists competing trials recruiting within 25 km.</p>
      </div>
      <section className="metrics">
        <Metric label="Sites shown" value={points.length.toLocaleString('en-IN')} sub={activeOnly ? 'Active trials only' : 'All trials with coordinates'} />
        <Metric label="Trials shown" value={trialCount.toLocaleString('en-IN')} sub={drug ? 'Filtered by drug' : 'Across all drugs'} />
        <Metric label="Countries" value={String(new Set(shown.flatMap(r => r.e.sites.map(s => s[2]))).size)} sub="With at least one site" />
        <Metric label="Busiest country" value={busiest[0]?.[0] || '—'} sub={busiest[0] ? `${busiest[0][1]} sites` : ''} />
      </section>
      <section className="card pad">
        <div className="toolbar" style={{ padding: 0, marginBottom: 12 }}>
          <select className="field" value={drug} onChange={e => setDrug(e.target.value)} aria-label="Drug"><option value="">All drugs</option>{drugOptions.map(([id, l]) => <option key={id} value={id}>{l}</option>)}</select>
          <select className="field" value={country} onChange={e => setCountry(e.target.value)} aria-label="Country"><option value="">All countries</option>{countries.map(c => <option key={c}>{c}</option>)}</select>
          <label className="check"><input type="checkbox" checked={activeOnly} onChange={e => setActiveOnly(e.target.checked)} /> Active trials only</label>
        </div>
        {sites === null ? <div className="empty">Loading sites…</div> : points.length ? <PointsMap key={`${drug}|${country}|${activeOnly}`} points={points} height={560} />
          : <div className="empty"><strong>No sites in this view</strong>Try another drug or country.</div>}
        {busiest.length > 1 && <p className="t-meta" style={{ marginTop: 10 }}>Most sites: {busiest.map(([c, n]) => `${c} (${n})`).join(' · ')}. <Link href="/">Browse the trial list</Link></p>}
      </section>
      <footer className="footer">Site coordinates as published on ClinicalTrials.gov. Map data © OpenStreetMap contributors.</footer>
    </main>
  </>;
}
