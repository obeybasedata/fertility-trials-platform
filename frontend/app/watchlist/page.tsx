'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMemo } from 'react';
import { SignInControl } from '../components/Editing';
import { trialHref } from '../components/TrialDetail';
import { Metric, TopBar } from '../components/ui';
import type { SearchSpec, Trial } from '../lib/data';
import { companyHref, drugHref, fmtIST, matchesSearch, restoreSearch, useCompanies, useDataset, useHistory, useNews } from '../lib/data';
import { useEditing } from '../lib/editing';
import type { Follow } from '../lib/editing';

const KIND_TITLE: Record<string, string> = { trial: 'Trials', drug: 'Drugs', company: 'Companies', search: 'Saved searches' };
const DAYS = 7;

export default function WatchlistPage() {
  const ed = useEditing();
  const router = useRouter();
  const { trials, drugs, metadata, loading, error } = useDataset();
  const history = useHistory(true);
  const news = useNews();
  const companies = useCompanies();
  const since = new Date(Date.now() - DAYS * 864e5).toISOString();
  const drugNames = useMemo(() => new Map(drugs.map(d => [d.id, d.name])), [drugs]);

  /** The trials behind each followed item. */
  const trialsOf = (f: Follow): Trial[] => {
    if (f.kind === 'trial') return trials.filter(t => t.registry_id === f.target || (t.registrations || []).some(r => r.id === f.target));
    if (f.kind === 'drug') return trials.filter(t => (t.drug_ids || []).includes(f.target));
    if (f.kind === 'company') return trials.filter(t => t.company_id === f.target);
    try { const s = JSON.parse(f.target) as SearchSpec; return trials.filter(t => matchesSearch(t, s, drugNames)); } catch { return []; }
  };
  const recent = (ts: Trial[]) => {
    const ids = new Set(ts.map(t => t.registry_id));
    const h = (history || []).filter(x => ids.has(x.registry_id) && x.detected_at >= since);
    return { added: h.filter(x => x.change_type === 'added'), changed: h.filter(x => x.change_type !== 'added') };
  };
  const newsOf = (f: Follow, ts: Trial[]) => {
    const ids = new Set(ts.map(t => t.registry_id));
    const cname = f.kind === 'company' ? companies?.find(c => c.id === f.target)?.name : null;
    return (news?.items || []).filter(i => (i.found_at || '') >= since && (
      (f.kind === 'drug' && i.drug_ids.includes(f.target)) || (cname && i.company === cname) ||
      i.trial_ids.some(t => ids.has(t)) || (f.kind !== 'search' && i.related_trial_ids.some(t => ids.has(t)))));
  };
  const hrefOf = (f: Follow) => f.kind === 'trial' ? trialHref(f.target) : f.kind === 'drug' ? drugHref(f.target) : f.kind === 'company' ? companyHref(f.target) : '/';

  const rows = ed.follows.map(f => { const ts = trialsOf(f); return { f, ts, ...recent(ts), news: newsOf(f, ts) }; });
  const totals = rows.reduce((a, r) => ({ added: a.added + r.added.length, changed: a.changed + r.changed.length, news: a.news + r.news.length }), { added: 0, changed: 0, news: 0 });

  return <>
    <TopBar active="watchlist" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>My watchlist</h2>
        <p>What changed in the last {DAYS} days for the trials, drugs, companies and searches you follow. The same summary is emailed to you every Monday when the weekly digest is switched on.</p>
      </div>
      {!ed.configured && <div className="card note">Following needs the site's Supabase connection, which is not set up yet.</div>}
      {ed.configured && !ed.email && <div className="card pad"><p style={{ marginTop: 0 }}>Sign in to see and manage what you follow.</p><SignInControl /></div>}
      {ed.email && <>
        <section className="metrics">
          <Metric label="Following" value={String(ed.follows.length)} sub={Object.entries(KIND_TITLE).map(([k, t]) => `${ed.follows.filter(f => f.kind === k).length} ${t.toLowerCase()}`).join(' · ')} />
          <Metric label="New trials" value={String(totals.added)} sub={`Last ${DAYS} days`} />
          <Metric label="Trial changes" value={String(totals.changed)} sub={`Last ${DAYS} days`} />
          <Metric label="News" value={String(totals.news)} sub={`Found in the last ${DAYS} days`} />
        </section>
        {!ed.follows.length && <div className="card note" style={{ marginTop: 16 }}>You don’t follow anything yet. Use ☆ Follow on a trial, drug or company page, or on the trials list after filtering to save a search.</div>}
        {Object.entries(KIND_TITLE).map(([kind, title]) => {
          const list = rows.filter(r => r.f.kind === kind);
          if (!list.length) return null;
          return <section key={kind} className="card" style={{ marginTop: 16 }}>
            <div className="toolbar"><strong>{title}</strong><span className="t-meta">{list.length}</span></div>
            <table className="table"><thead><tr><th>Item</th><th className="num">Trials</th><th className="num">New ({DAYS}d)</th><th className="num">Changed ({DAYS}d)</th><th>Latest</th><th className="num">News</th><th /></tr></thead>
              <tbody>{list.map(r => {
                const last = [...r.added, ...r.changed].sort((a, b) => b.detected_at.localeCompare(a.detected_at))[0];
                return <tr key={r.f.id} className="static">
                  <td>{kind === 'search'
                    ? <button className="linklike" onClick={() => { try { restoreSearch(JSON.parse(r.f.target)); } catch { /* bad saved search */ } router.push('/'); }}>{r.f.label}</button>
                    : <Link href={hrefOf(r.f)}>{r.f.label}</Link>}
                    <div className="t-meta">Following since {fmtIST(r.f.created_at).split(',')[0]}</div></td>
                  <td className="num">{r.ts.length}</td><td className="num">{r.added.length || '—'}</td><td className="num">{r.changed.length || '—'}</td>
                  <td className="t-meta">{last ? <><Link href={trialHref(last.registry_id, 'history')}>{last.registry_id}</Link>: {last.summary || (last.change_type === 'added' ? 'new trial' : 'updated')}</> : '—'}</td>
                  <td className="num">{r.news.length ? r.news.map(n => <div key={n.id}><a href={n.url} target="_blank" rel="noreferrer" title={n.title}>{n.title.slice(0, 40)}…</a></div>) : '—'}</td>
                  <td><button className="linklike danger" onClick={() => ed.unfollow(r.f.id)}>Unfollow</button></td>
                </tr>;
              })}</tbody>
            </table>
          </section>;
        })}
      </>}
    </main>
  </>;
}
