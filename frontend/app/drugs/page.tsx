'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { TrialDrawer } from '../components/TrialDrawer';
import type { DrawerTab } from '../components/TrialDrawer';
import { BackIcon, BarList, DownloadIcon, ExternalIcon, Facts, Metric, Pager, SearchIcon, Section, StatusPill, TopBar, YearColumns } from '../components/ui';
import type { BarDatum } from '../components/ui';
import type { Drug, Trial } from '../lib/data';
import { ACTIVE_STATUSES, PAGE_SIZE, downloadCsv, drugHref, fmtDate, humanize, phaseLabel, sponsorGroup, sponsorTypeLabel, useDataset } from '../lib/data';

export default function DrugsPage() {
  return <Suspense fallback={null}><DrugsInner /></Suspense>;
}

const PHASE_ORDER = ['Early 1', '1', '1/2', '2', '2/3', '3', '4', 'N/A', '—'];
function phaseKey(t: Trial): string {
  const label = phaseLabel(t.phase);
  return label.startsWith('Phase ') ? label.slice(6) : label;
}
function countBy<T>(items: T[], key: (item: T) => string | string[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const it of items) {
    const k = key(it);
    for (const v of Array.isArray(k) ? k : [k]) if (v) m.set(v, (m.get(v) || 0) + 1);
  }
  return m;
}
const ranked = (m: Map<string, number>): BarDatum[] => [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([label, value]) => ({ label, value }));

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
      <footer className="footer">Trial counts from ClinicalTrials.gov. Drug class, mechanism and indications from US FDA labels via openFDA; not medical advice.</footer>
    </main>
  </>;
}

/* ============================== List ============================== */
function DrugList({ drugs, trialsById, loading }: { drugs: Drug[]; trialsById: Map<string, Trial>; loading: boolean }) {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [cls, setCls] = useState('');
  const [sort, setSort] = useState<'trials' | 'active' | 'industry' | 'name'>('trials');
  const [hideGeneric, setHideGeneric] = useState(false);
  const [page, setPage] = useState(0);

  const rows = useMemo(() => drugs.map(d => {
    const ts = d.trial_ids.map(id => trialsById.get(id)).filter((t): t is Trial => Boolean(t));
    const latest = ts.map(t => t.first_posted || '').sort().pop() || '';
    return { d, total: ts.length, active: ts.filter(t => ACTIVE_STATUSES.includes(t.status)).length, industry: ts.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length, latest };
  }), [drugs, trialsById]);
  const classes = useMemo(() => [...new Set(drugs.map(d => d.cls).filter(Boolean))].sort(), [drugs]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = rows.filter(r => (!cls || r.d.cls === cls) && (!hideGeneric || !r.d.generic)
      && (!q || [r.d.name, r.d.cls, ...r.d.names_seen, ...(r.d.fda?.brand_names || [])].join(' ').toLowerCase().includes(q)));
    const by = { trials: (r: typeof rows[0]) => r.total, active: (r: typeof rows[0]) => r.active, industry: (r: typeof rows[0]) => r.industry, name: () => 0 };
    return list.sort((a, b) => (sort === 'name' ? a.d.name.localeCompare(b.d.name) : by[sort](b) - by[sort](a) || a.d.name.localeCompare(b.d.name)));
  }, [rows, query, cls, sort, hideGeneric]);
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return <>
    <div className="page-head">
      <h2>Drug profiles</h2>
      <p>Every drug studied in the tracked fertility trials. Brand names, abbreviations and spelling variants are grouped into one profile. Open a drug to see its trials, sponsors, development stage and FDA label details.</p>
    </div>
    <section className="card">
      <div className="toolbar">
        <label className="search"><SearchIcon /><input className="field" placeholder="Search drug, brand name or class (e.g. Gonal-f, letrozole, GnRH)" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
        <select className="field" value={cls} onChange={e => { setCls(e.target.value); setPage(0); }} aria-label="Drug class" style={{ maxWidth: 260 }}>
          <option value="">All drug classes</option>{classes.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="field" value={sort} onChange={e => setSort(e.target.value as typeof sort)} aria-label="Sort">
          <option value="trials">Most trials</option><option value="active">Most active trials</option><option value="industry">Most industry trials</option><option value="name">A–Z</option>
        </select>
        <label className="check"><input type="checkbox" checked={hideGeneric} onChange={e => { setHideGeneric(e.target.checked); setPage(0); }} /> Hide unspecified (e.g. "GnRH agonist")</label>
      </div>
      <div className="resultline"><span>{loading ? 'Loading drugs…' : `${filtered.length} drug${filtered.length === 1 ? '' : 's'}`}</span></div>
      <div style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead><tr><th>Drug</th><th className="num">Trials</th><th className="num hide-sm">Active</th><th className="num hide-sm">Industry</th><th className="hide-md">Latest trial posted</th></tr></thead>
          <tbody>
            {pageRows.map(r => <tr key={r.d.id} onClick={() => router.push(drugHref(r.d.id))}>
              <td><div className="t-title"><Link href={drugHref(r.d.id)} onClick={e => e.stopPropagation()} style={{ color: 'var(--text)' }}>{r.d.name}</Link></div><div className="t-meta">{r.d.cls || r.d.fda?.pharm_class_epc?.[0] || 'Class not classified'}{r.d.fda?.brand_names?.length ? ` · ${r.d.fda.brand_names.slice(0, 3).join(', ')}` : ''}</div></td>
              <td className="num"><strong>{r.total}</strong></td>
              <td className="num hide-sm">{r.active}</td>
              <td className="num hide-sm">{r.industry}</td>
              <td className="hide-md nowrap">{fmtDate(r.latest)}</td>
            </tr>)}
          </tbody>
        </table>
        {!loading && !pageRows.length && <div className="empty"><strong>No drugs match</strong>Try a different search.</div>}
      </div>
      <Pager page={page} total={filtered.length} onChange={setPage} />
    </section>
  </>;
}

/* ============================== Profile ============================== */
function DrugProfile({ drug, trialsById, drugsById }: { drug: Drug; trialsById: Map<string, Trial>; drugsById: Map<string, Drug> }) {
  const trials = useMemo(() => drug.trial_ids.map(id => trialsById.get(id)).filter((t): t is Trial => Boolean(t)), [drug, trialsById]);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [sponsor, setSponsor] = useState('');
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('overview');
  const [showFullLabel, setShowFullLabel] = useState(false);
  const closeTrial = useCallback(() => setOpenId(null), []);
  useEffect(() => { window.scrollTo(0, 0); }, [drug.id]);

  const industry = trials.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const active = trials.filter(t => ACTIVE_STATUSES.includes(t.status)).length;
  const countries = countBy(trials, t => t.country_names);
  const phases: BarDatum[] = (() => {
    const m = countBy(trials, phaseKey);
    return PHASE_ORDER.filter(p => m.has(p)).map(p => ({ label: p === 'N/A' ? 'Not applicable' : p === '—' ? 'Not stated' : `Phase ${p}`, value: m.get(p)! }));
  })();
  const statuses = ranked(countBy(trials, t => humanize(t.status) || 'Unknown'));
  const sponsors = ranked(countBy(trials, t => t.sponsor)).map(d => ({ ...d, onClick: () => { setSponsor(d.label); setPage(0); document.getElementById('drug-trials')?.scrollIntoView({ behavior: 'smooth' }); } }));
  const conditions = ranked(countBy(trials, t => [...new Set(t.conditions)]));
  const years = new Map<number, number>();
  trials.forEach(t => { const y = Number((t.first_posted || '').slice(0, 4)); if (y) years.set(y, (years.get(y) || 0) + 1); });
  const thisYear = new Date().getFullYear();
  const combined = ranked(countBy(trials, t => (t.drug_ids || []).filter(id => id !== drug.id && drugsById.has(id))))
    .map(d => ({ label: drugsById.get(d.label)!.name, value: d.value, href: drugHref(d.label) }));
  const topSponsorTypes = ranked(countBy(trials, t => sponsorTypeLabel(t.sponsor_type)));

  const filtered = trials.filter(t => (!status || t.status === status) && (!sponsor || t.sponsor === sponsor)
    && (!query || `${t.registry_id} ${t.title} ${t.sponsor} ${t.conditions.join(' ')}`.toLowerCase().includes(query.toLowerCase())))
    .sort((a, b) => (b.first_posted || '').localeCompare(a.first_posted || ''));
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const fda = drug.fda;
  const otherNames = (() => {
    const seen = new Set([drug.name.toLowerCase()]);
    const out: string[] = [];
    for (const raw of [...(fda?.brand_names || []), ...drug.names_seen]) {
      const n = raw.replace(/[®™]/g, '').replace(/\s+/g, ' ').trim();
      if (!n || n.length > 32 || /\d/.test(n) || /[+;]/.test(n) || seen.has(n.toLowerCase())) continue;
      seen.add(n.toLowerCase()); out.push(n);
    }
    return out.slice(0, 10);
  })();
  const openTrial = openId ? trialsById.get(openId) || null : null;
  const drugNames = new Map([...drugsById.values()].map(d => [d.id, d.name]));

  return <>
    <div className="crumbs"><Link href="/drugs/"><BackIcon /> All drugs</Link></div>

    <section className="card profile-head">
      <div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          {drug.cls && <span className="tag">{drug.cls}</span>}
          {drug.generic && <span className="tag plain">Unspecified product</span>}
          {fda ? <span className="tag plain">US FDA label found</span> : <span className="tag plain">No US FDA label</span>}
        </div>
        <h2>{drug.name}</h2>
        {drug.about && <p className="lead">{drug.about}</p>}
        {otherNames.length > 0 && <div className="t-meta" style={{ marginTop: 8 }}><strong style={{ color: 'var(--muted)' }}>Also listed as:</strong> {otherNames.join(' · ')}</div>}
      </div>
      <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <button className="btn" onClick={() => document.getElementById('drug-trials')?.scrollIntoView({ behavior: 'smooth' })}>View trials</button>
        <button className="btn" onClick={() => downloadCsv(trials, drugNames, `${drug.id}_trials.csv`)}><DownloadIcon /> Export trials</button>
      </div>
    </section>

    <section className="metrics">
      <Metric label="Trials" value={String(trials.length)} sub="since 2015" />
      <Metric label="Industry-sponsored" value={String(industry)} sub={trials.length ? `${Math.round((industry / trials.length) * 100)}% of its trials` : ''} />
      <Metric label="Active trials" value={String(active)} sub="Recruiting, upcoming or ongoing" />
      <Metric label="Countries" value={String(countries.size)} sub={ranked(countries).slice(0, 2).map(c => c.label).join(', ')} />
    </section>

    <div className="grid2">
      <section className="card pad"><Section title="Development stage"><BarList data={phases} total={trials.length} max={10} /></Section></section>
      <section className="card pad"><Section title="Trial status"><BarList data={statuses} total={trials.length} /></Section></section>
      <section className="card pad span2"><Section title="Trials over time"><YearColumns counts={years} from={2015} to={thisYear} /></Section></section>
      <section className="card pad"><Section title="Top sponsors" aside={<span className="t-meta">{topSponsorTypes.map(s => `${s.label} ${s.value}`).join(' · ')}</span>}><BarList data={sponsors} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Conditions studied"><BarList data={conditions} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Countries"><BarList data={ranked(countries)} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Often studied with">{combined.length ? <BarList data={combined} unit="shared trials" /> : <div className="note">Not combined with other profiled drugs in these trials.</div>}</Section></section>
    </div>

    <section className="card pad" style={{ marginTop: 16 }}>
      <Section title="FDA label information" aside={fda?.set_id ? <a href={`https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=${fda.set_id}`} target="_blank" rel="noreferrer" className="t-meta">Full label on DailyMed <ExternalIcon /></a> : undefined}>
        {fda ? <>
          <Facts items={[
            ['Pharmacologic class', fda.pharm_class_epc.join(', ') || '—'],
            ['Mechanism', fda.pharm_class_moa.join(', ') || '—'],
            ['Route', fda.route.join(', ') || '—'],
            ['US brand names', fda.brand_names.join(', ') || '—'],
            ['Labelled by', fda.manufacturers.slice(0, 5).join(', ') + (fda.manufacturers.length > 5 ? ` +${fda.manufacturers.length - 5}` : '') || '—'],
            ['RxNorm ID', fda.rxcui ? <a href={`https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=${fda.rxcui}`} target="_blank" rel="noreferrer">{fda.rxcui}</a> : '—'],
          ]} />
          {fda.boxed_warning && <div className="warnbox"><strong>Boxed warning.</strong> {fda.boxed_warning}</div>}
          {fda.indications && <div style={{ marginTop: 16 }}>
            <div className="label-h">Approved uses (US label)</div>
            <p className={`prose ${showFullLabel ? '' : 'clamp'}`}>{fda.indications}</p>
          </div>}
          {fda.mechanism && <div style={{ marginTop: 12 }}>
            <div className="label-h">How it works</div>
            <p className={`prose ${showFullLabel ? '' : 'clamp'}`}>{fda.mechanism}</p>
          </div>}
          {(fda.indications.length > 300 || fda.mechanism.length > 300) && <button className="btn ghost" style={{ paddingLeft: 0 }} onClick={() => setShowFullLabel(v => !v)}>{showFullLabel ? 'Show less' : 'Read more'}</button>}
          <div className="t-meta" style={{ marginTop: 8 }}>The US label lists FDA-approved uses. Use in fertility treatment may be off-label.</div>
        </> : <div className="note">No US FDA drug label was found for this drug. It may be approved only outside the US (for example in Europe or China), sold as a supplement, investigational, or not a single named product.</div>}
      </Section>
    </section>

    <section className="card" id="drug-trials" style={{ marginTop: 16 }}>
      <div className="toolbar">
        <strong style={{ marginRight: 8 }}>Trials with {drug.name}</strong>
        <label className="search"><SearchIcon /><input className="field" placeholder="Search these trials" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
        <select className="field" value={status} onChange={e => { setStatus(e.target.value); setPage(0); }} aria-label="Status">
          <option value="">Any status</option>{[...new Set(trials.map(t => t.status))].sort().map(s => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
        {sponsor && <button className="btn" onClick={() => setSponsor('')}>Sponsor: {sponsor} ✕</button>}
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead><tr><th>Trial</th><th className="hide-sm">Sponsor</th><th className="hide-md">Phase</th><th>Status</th><th className="hide-md">First posted</th></tr></thead>
          <tbody>
            {pageRows.map(t => <tr key={t.registry_id} onClick={() => { setOpenId(t.registry_id); setDrawerTab('overview'); }}>
              <td style={{ minWidth: 260 }}><div className="t-title">{t.title}</div><div className="t-meta"><span className="mono">{t.registry_id}</span> · {t.conditions.slice(0, 2).join(', ')}</div></td>
              <td className="hide-sm" style={{ minWidth: 160 }}><div>{t.sponsor}</div><div className="t-meta">{sponsorGroup(t.sponsor_type) === 'industry' ? <span className="tag">Industry</span> : sponsorTypeLabel(t.sponsor_type)}</div></td>
              <td className="hide-md nowrap">{phaseLabel(t.phase)}</td>
              <td><StatusPill status={t.status} /></td>
              <td className="hide-md nowrap">{fmtDate(t.first_posted)}</td>
            </tr>)}
          </tbody>
        </table>
        {!pageRows.length && <div className="empty"><strong>No trials match</strong>Change the search or status filter.</div>}
      </div>
      <Pager page={page} total={filtered.length} onChange={setPage} />
    </section>

    {openTrial && <TrialDrawer trial={openTrial} drugsById={drugsById} tab={drawerTab} onTab={setDrawerTab} onClose={closeTrial} />}
  </>;
}
