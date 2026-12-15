'use client';

import Link from 'next/link';
import { useMemo } from 'react';
import { FollowButton } from '../components/Editing';
import { DownloadIcon, Metric, Pager, SearchIcon, TopBar } from '../components/ui';
import { PAGE_SIZE, companyHref, useCompanies, useDataset, useNews, usePersistentState } from '../lib/data';
import { downloadXlsx } from '../lib/xlsx';

export default function CompaniesPage() {
  const { metadata, loading, error } = useDataset();
  const companies = useCompanies();
  const news = useNews();
  const [q, setQ] = usePersistentState('companies.q', '');
  const [kind, setKind] = usePersistentState<'industry' | 'all' | 'other'>('companies.kind', 'industry');
  const [sort, setSort] = usePersistentState<'trials' | 'active' | 'name'>('companies.sort', 'trials');
  const [page, setPage] = usePersistentState('companies.page', 0);
  const newsBy = useMemo(() => {
    const m = new Map<string, number>();
    (news?.items || []).forEach(i => m.set(i.company, (m.get(i.company) || 0) + 1));
    return m;
  }, [news]);
  const rows = useMemo(() => (companies || [])
    .filter(c => kind === 'all' || (kind === 'industry' ? c.industry : !c.industry))
    .filter(c => !q || `${c.name} ${c.spellings.join(' ')} ${c.drugs.map(d => d.name).join(' ')}`.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => sort === 'name' ? a.name.localeCompare(b.name) : sort === 'active' ? b.active - a.active
      : (b.trial_ids.length + b.collab_trial_ids.length) - (a.trial_ids.length + a.collab_trial_ids.length)), [companies, kind, q, sort]);
  const all = companies || [];
  const shown = rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const exportRows = () => downloadXlsx('fertility_companies', ['Company', 'Type', 'Industry', 'Trials as sponsor', 'Trials as collaborator', 'Active trials', 'Drugs (trials)', 'Countries', 'Registry spellings', 'Website', 'Page'],
    rows.map(c => [c.name, c.type, c.industry ? 'Yes' : 'No', c.trial_ids.length, c.collab_trial_ids.length, c.active, c.drugs.map(d => `${d.name} (${d.trials})`).join('; '),
      c.countries.join('; '), c.spellings.join('; '), c.website, `${location.origin}${location.pathname.replace(/companies\/?$/, '')}company/?id=${c.id}`]), 'Companies');
  return <>
    <TopBar active="companies" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Companies &amp; sponsors</h2>
        <p>Every sponsor in the database as one company, however the registries spell it, with its trials, drugs and news.</p>
      </div>
      <section className="metrics">
        <Metric label="Industry companies" value={String(all.filter(c => c.industry).length)} sub="Pharma, biotech, CROs and clinics listed as industry" />
        <Metric label="Other sponsors" value={String(all.filter(c => !c.industry).length)} sub="Universities, hospitals, governments" />
        <Metric label="With active trials" value={String(all.filter(c => c.industry && c.active > 0).length)} sub="Industry companies recruiting or running" />
        <Metric label="Spellings merged" value={String(all.reduce((a, c) => a + Math.max(0, c.spellings.length - 1), 0))} sub="Extra registry spellings folded into a company" />
      </section>
      <section className="card" style={{ marginTop: 16 }}>
        <div className="toolbar">
          <label className="search"><SearchIcon /><input className="field" placeholder="Search company, spelling or drug" value={q} onChange={e => { setQ(e.target.value); setPage(0); }} aria-label="Search companies" /></label>
          <div className="segmented">{(['industry', 'other', 'all'] as const).map(k => <button key={k} className={kind === k ? 'on' : ''} onClick={() => { setKind(k); setPage(0); }}>{k === 'industry' ? 'Industry' : k === 'other' ? 'Academic & other' : 'All'}</button>)}</div>
          <select className="field" value={sort} onChange={e => setSort(e.target.value as typeof sort)} aria-label="Sort"><option value="trials">Most trials</option><option value="active">Most active trials</option><option value="name">Name A–Z</option></select>
          <span className="t-meta">{rows.length} companies</span>
          <button className="btn" style={{ marginLeft: 'auto' }} onClick={exportRows} disabled={!rows.length}><DownloadIcon /> Export Excel</button>
        </div>
        <div style={{ overflowX: 'auto' }}><table className="table">
          <thead><tr><th>Company</th><th>Type</th><th className="num">Trials</th><th className="num">As collaborator</th><th className="num">Active</th><th>Main drugs</th><th className="num">News</th><th /></tr></thead>
          <tbody>{shown.map(c => <tr key={c.id} className="static">
            <td><Link href={companyHref(c.id)}><strong>{c.name}</strong></Link>{c.spellings.length > 1 && <div className="t-meta">{c.spellings.length} registry spellings</div>}</td>
            <td className="t-meta">{c.type}</td>
            <td className="num">{c.trial_ids.length}</td><td className="num">{c.collab_trial_ids.length || '—'}</td><td className="num">{c.active || '—'}</td>
            <td className="t-meta">{c.drugs.slice(0, 3).map(d => d.name).join(', ') || '—'}</td>
            <td className="num">{newsBy.get(c.name) || '—'}</td>
            <td><FollowButton kind="company" target={c.id} label={c.name} small /></td>
          </tr>)}</tbody>
        </table></div>
        {!companies && <div className="note" style={{ margin: 16 }}>Loading companies…</div>}
        <div style={{ padding: '0 16px 16px' }}><Pager page={page} total={rows.length} onChange={setPage} /></div>
      </section>
    </main>
  </>;
}
