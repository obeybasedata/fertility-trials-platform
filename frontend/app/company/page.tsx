'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useMemo, useState } from 'react';
import { FollowButton } from '../components/Editing';
import { NewsList, UpcomingList } from '../components/News';
import { ProgrammeTable } from '../components/Programmes';
import { trialHref } from '../components/TrialDetail';
import { BackIcon, DownloadIcon, ExternalIcon, Metric, Section, StatusPill, TopBar } from '../components/ui';
import type { Trial, UpcomingRow } from '../lib/data';
import { drugHref, fmtDate, fmtMonth, phaseLabel, trialExportRows, TRIAL_EXPORT_HEADERS, useCompanies, useDataset, useNews } from '../lib/data';
import { downloadXlsx } from '../lib/xlsx';

export default function CompanyPage() {
  return <Suspense fallback={null}><CompanyInner /></Suspense>;
}

function CompanyInner() {
  const id = useSearchParams().get('id') || '';
  const { trials, drugs, metadata, loading, error } = useDataset();
  const companies = useCompanies();
  const news = useNews();
  const [role, setRole] = useState<'all' | 'lead' | 'collab'>('all');
  const c = companies?.find(x => x.id === id);
  const byId = useMemo(() => new Map(trials.map(t => [t.registry_id, t])), [trials]);
  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const lead = (c?.trial_ids || []).map(i => byId.get(i)).filter((t): t is Trial => Boolean(t));
  const collab = (c?.collab_trial_ids || []).map(i => byId.get(i)).filter((t): t is Trial => Boolean(t));
  const list = (role === 'lead' ? lead : role === 'collab' ? collab : [...lead, ...collab])
    .sort((a, b) => (b.start_date || '').localeCompare(a.start_date || ''));
  const ids = new Set([...lead, ...collab].map(t => t.registry_id));
  const items = (news?.items || []).filter(i => c && (i.company === c.name || i.trial_ids.some(t => ids.has(t)) || i.related_trial_ids.some(t => ids.has(t))));
  const upcoming: UpcomingRow[] = [
    ...items.flatMap(i => i.upcoming.filter(u => !u.past).map((u, n) => ({ key: `${i.id}-${n}`, when: u.when, sort: u.by, text: u.text, source: 'company' as const, item: i }))),
    ...(news?.registry_upcoming || []).filter(m => ids.has(m.trial_id) && m.event.startsWith('Primary'))
      .map(m => ({ key: `${m.trial_id}-${m.event}`, when: fmtMonth(m.date), sort: m.date, text: `${m.event} · ${m.title}`, source: 'registry' as const, trialId: m.trial_id, estimated: m.estimated })),
  ].sort((a, b) => a.sort.localeCompare(b.sort));
  const drugNames = new Map(drugs.map(d => [d.id, d.name]));
  const phases = Object.entries(c?.phases || {}).sort((a, b) => b[1] - a[1]);
  // Products this company holds approvals or patents for, matched on its name (Drugs@FDA, EMA, Orange Book holders).
  const key = (s: string) => s.toLowerCase().replace(/[^a-z0-9 ]/g, ' ').replace(/\b(pharmaceuticals?|pharma|inc|ltd|limited|gmbh|ag|sa|nv|n v|bv|plc|llc|corp|corporation|co|research|development|usa|us|the)\b/g, ' ').replace(/\s+/g, ' ').trim();
  const mine = (holder: string) => { if (!c || !holder) return false; const h = key(holder), names = [c.name, ...c.spellings].map(key).filter(n => n.length >= 4); return names.some(n => h.includes(n) || n.includes(h) && h.length >= 4); };
  const products = drugs.flatMap(d => [
    ...(d.approvals?.us && mine(d.approvals.us.holder) ? [{ drug: d, region: 'US', name: d.approvals.us.brands.join(', ') || d.name, date: d.approvals.us.date, url: d.approvals.us.url, status: 'Approved' }] : []),
    ...(d.approvals?.eu || []).filter(m => mine(m.holder)).map(m => ({ drug: d, region: 'EU', name: m.name, date: m.date, url: m.url, status: m.status })),
  ]);
  const patents = drugs.flatMap(d => (d.approvals?.us_patents || []).filter(p => mine(p.holder)).map(p => ({ drug: d, ...p })));
  const deals = items.filter(i => i.company === c?.name && i.kinds.some(k => k === 'partnership' || k === 'business'));

  return <>
    <TopBar active="companies" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="crumbs"><Link href="/companies/"><BackIcon /> All companies</Link></div>
      {companies && !c && <div className="card empty" style={{ marginTop: 24 }}><strong>Company not found</strong><Link href="/companies/">Back to all companies</Link></div>}
      {c && <>
        <section className="card pad">
          <div className="co-head">
            <div>
              <div className="t-meta">{c.type}{c.in_sheet ? ' · in the industry sheet' : ''}</div>
              <h2 style={{ margin: '4px 0 6px' }}>{c.name}</h2>
              <div className="co-links t-meta">
                {c.website && <a href={c.website} target="_blank" rel="noreferrer">Website <ExternalIcon /></a>}
                {c.press_pages.slice(0, 1).map(u => <a key={u} href={u} target="_blank" rel="noreferrer">Press releases <ExternalIcon /></a>)}
                {c.investor_pages.slice(0, 1).map(u => <a key={u} href={u} target="_blank" rel="noreferrer">Investors <ExternalIcon /></a>)}
                {c.note && <span>Sheet note: {c.note}</span>}
              </div>
              {c.spellings.length > 1 && <div className="t-meta" style={{ marginTop: 6 }}>Registered as: {c.spellings.join(' · ')}</div>}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <FollowButton kind="company" target={c.id} label={c.name} />
              <button className="btn" onClick={() => downloadXlsx(`${c.id}_trials`, TRIAL_EXPORT_HEADERS, trialExportRows([...lead, ...collab], drugNames), 'Trials')}><DownloadIcon /> Export trials</button>
            </div>
          </div>
        </section>

        <section className="metrics" style={{ marginTop: 16 }}>
          <Metric label="Trials as sponsor" value={String(c.trial_ids.length)} sub={c.first_year && c.first_year !== '9999' ? `Since ${c.first_year}` : undefined} />
          <Metric label="As collaborator" value={String(c.collab_trial_ids.length)} sub="Industry partner on another sponsor's trial" />
          <Metric label="Active" value={String(c.active)} sub="Recruiting, upcoming or ongoing" />
          <Metric label="Drugs" value={String(c.drugs.length)} sub={c.drugs.slice(0, 2).map(d => d.name).join(', ') || undefined} />
        </section>

        <div className="grid2" style={{ marginTop: 16 }}>
          <section className="card pad">
            <Section title="Drugs in its trials">
              {c.drugs.length ? <div className="chips">{c.drugs.map(d => <Link key={d.id} href={drugHref(d.id)} className="chip-link">{d.name} <strong>{d.trials}</strong></Link>)}</div>
                : <div className="note">No catalogued drug in its trials.</div>}
            </Section>
            <Section title="By phase">
              <div className="chips">{phases.map(([p, n]) => <span key={p} className="chip-link">{phaseLabel(p.split('/'))} <strong>{n}</strong></span>)}</div>
            </Section>
            {c.countries.length > 0 && <Section title="Main countries"><p className="t-meta" style={{ margin: 0 }}>{c.countries.join(' · ')}</p></Section>}
          </section>
          <section className="card pad">
            <Section title="Coming up"><UpcomingList rows={upcoming} showTrial limit={6} /></Section>
          </section>
        </div>

        {(() => { const progs = (news?.programmes || []).filter(p => { if (!c) return false; const n = (x: string) => x.toLowerCase().replace(/[^a-z0-9]/g, ''); const a = n(p.company), b2 = n(c.name); return a.length > 3 && b2.length > 3 && (a.startsWith(b2) || b2.startsWith(a)); }); return progs.length > 0 && <section className="card pad" style={{ marginTop: 16 }}>
          <Section title={`Company-reported programmes (${progs.length})`} aside={<span className="t-meta">From its press releases and investor decks, registered or not</span>}>
            <ProgrammeTable programmes={progs} showCompany={false} />
          </Section>
        </section>; })()}

        <section className="card" style={{ marginTop: 16 }}>
          <div className="toolbar">
            <strong>Trials</strong>
            <div className="segmented">{(['all', 'lead', 'collab'] as const).map(k => <button key={k} className={role === k ? 'on' : ''} onClick={() => setRole(k)}>
              {k === 'all' ? `All (${lead.length + collab.length})` : k === 'lead' ? `As sponsor (${lead.length})` : `As collaborator (${collab.length})`}</button>)}</div>
          </div>
          <div style={{ overflowX: 'auto' }}><table className="table">
            <thead><tr><th>Trial</th><th>Drugs</th><th>Phase</th><th>Status</th><th>Start</th><th /></tr></thead>
            <tbody>{list.map(t => <tr key={t.registry_id} className="static">
              <td><Link href={trialHref(t.registry_id)}>{t.title}</Link><div className="t-meta mono">{t.registry_id}{collab.includes(t) ? ` · collaborator (sponsor: ${t.sponsor})` : ''}</div></td>
              <td className="t-meta">{(t.drug_ids || []).map(d => drugNames.get(d) || d).join(', ') || '—'}</td>
              <td className="nowrap">{phaseLabel(t.phase)}</td><td><StatusPill status={t.status} /></td><td className="nowrap t-meta">{fmtDate(t.start_date)}</td>
              <td><FollowButton kind="trial" target={t.registry_id} label={t.title.slice(0, 140)} small /></td>
            </tr>)}</tbody>
          </table></div>
        </section>

        {(products.length > 0 || patents.length > 0 || deals.length > 0) && <div className="grid2" style={{ marginTop: 16 }}>
          <section className="card pad">
            <Section title={`Approved products${products.length ? ` (${products.length})` : ''}`} aside={<span className="t-meta">Drugs@FDA · EMA</span>}>
              {products.length ? <table className="mini"><tbody>{products.map((x, i) => <tr key={i}>
                <td>{x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.name}</a> : x.name}<div className="t-meta"><Link href={drugHref(x.drug.id)}>{x.drug.name}</Link></div></td>
                <td>{x.region}</td><td>{x.status}</td><td className="nowrap">{fmtDate(x.date)}</td></tr>)}</tbody></table>
                : <div className="note">No US or EU approval found under this company’s name.</div>}
              {patents.length > 0 && <><div className="hero-label" style={{ marginTop: 14 }}>US patents listed (Orange Book)</div>
                <table className="mini"><tbody>{patents.slice(0, 12).map(p => <tr key={p.patent + p.application}><td><a href={p.url} target="_blank" rel="noreferrer" className="mono">US {p.patent}</a></td><td>{p.trade_name}</td><td className="nowrap">expires {fmtDate(p.expires)}</td></tr>)}</tbody></table></>}
            </Section>
          </section>
          <section className="card pad">
            <Section title={`Deals & funding news${deals.length ? ` (${deals.length})` : ''}`}>
              {deals.length ? <NewsList items={deals} drugsById={drugsById} limit={4} /> : <div className="note">No partnership, licensing or financing news found in this company’s press releases yet.</div>}
            </Section>
          </section>
        </div>}

        <section className="card pad" style={{ marginTop: 16 }}>
          <Section title={`Company news${items.length ? ` (${items.length})` : ''}`}>
            {items.length ? <NewsList items={items} drugsById={drugsById} limit={6} /> : <div className="note">{c.in_sheet ? 'No press release about our trials or drugs found yet.' : 'This sponsor has no press pages in the industry sheet.'}</div>}
          </Section>
        </section>
      </>}
    </main>
  </>;
}
