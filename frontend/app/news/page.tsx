'use client';

import { useMemo } from 'react';
import { Abstracts } from '../components/Abstracts';
import { DeckList, NewsList, UpcomingList, KIND_LABEL } from '../components/News';
import { DownloadIcon, Metric, Section, TopBar } from '../components/ui';
import { downloadXlsx } from '../lib/xlsx';
import type { DeckView, UpcomingRow } from '../lib/data';
import { fmtIST, fmtMonth, useDataset, useNews, usePersistentState } from '../lib/data';

export default function NewsPage() {
  const { drugs, metadata, loading, error } = useDataset();
  const news = useNews();
  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const [company, setCompany] = usePersistentState('news.company', '');
  const [kind, setKind] = usePersistentState('news.kind', '');
  const [q, setQ] = usePersistentState('news.q', '');
  const [who, setWho] = usePersistentState<'industry' | 'all'>('news.who', 'industry');
  const [impact, setImpact] = usePersistentState('news.impact', '');
  const items = useMemo(() => (news?.items || []).filter(i =>
    (!company || i.company === company) && (!kind || i.kinds.includes(kind)) && (!impact || i.impact === impact) &&
    (!q || `${i.title} ${i.summary} ${i.trial_ids.join(' ')} ${i.drug_ids.map(d => drugsById.get(d)?.name || d).join(' ')}`.toLowerCase().includes(q.toLowerCase()))), [news, company, kind, impact, q, drugsById]);
  const deckViews: DeckView[] = useMemo(() => (news?.decks || []).filter(d => !company || d.company === company)
    .map(deck => ({ deck, facts: deck.facts.filter(f => !q || `${deck.title} ${f.text} ${f.trial_ids.join(' ')} ${f.drug_ids.map(d => drugsById.get(d)?.name || d).join(' ')}`.toLowerCase().includes(q.toLowerCase())) }))
    .filter(v => v.facts.length), [news, company, q, drugsById]);
  const companies = [...new Set([...(news?.items || []).map(i => i.company), ...(news?.decks || []).map(d => d.company)])].sort();
  const kinds = [...new Set((news?.items || []).flatMap(i => i.kinds))];
  const today = new Date().toISOString().slice(0, 10);
  const companyAhead: UpcomingRow[] = [...items.flatMap(i => i.upcoming.filter(u => !u.past).map((u, n) => ({ key: `${i.id}-${n}`, when: u.when, sort: u.by, text: u.text, source: 'company' as const, item: i }))),
    ...deckViews.flatMap(v => v.facts.flatMap(f => (f.upcoming || []).filter(u => u.by >= today).map((u, n) => ({ key: `${v.deck.id}-${f.page}-${n}`, when: u.when, sort: u.by, text: f.text, source: 'company' as const, deck: { company: v.deck.company, url: v.deck.url, page: f.page } }))))]
    .sort((a, b) => a.sort.localeCompare(b.sort));
  const registryAhead: UpcomingRow[] = (news?.registry_upcoming || []).filter(m => m.event.startsWith('Primary') && (who === 'all' || /industry/i.test(m.sponsor_type || '')))
    .filter(m => m.date <= `${new Date().getFullYear() + 1}-12-31`)
    .map(m => ({ key: `${m.trial_id}-${m.event}`, when: fmtMonth(m.date), sort: m.date, text: `${m.title}${m.sponsor ? ` · ${m.sponsor}` : ''}`, source: 'registry' as const, trialId: m.trial_id, estimated: m.estimated }));

  return <>
    <TopBar active="news" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>News &amp; upcoming</h2>
        <p>Press releases and investor news from the companies behind the trials, kept only when they are about a trial or drug in this database, plus the dates still to come.</p>
      </div>
      {news === undefined && <div className="card empty loading-card"><span className="spinner" />Loading news…</div>}
      {news === null && <div className="card empty">News appears after the news agent’s first run.</div>}
      {news && <>
        <section className="metrics">
          <Metric label="Articles" value={String(news.items.length)} sub={`From ${companies.length} ${companies.length === 1 ? 'company' : 'companies'}`} />
          <Metric label="Said to be coming" value={String(news.items.reduce((a, i) => a + i.upcoming.filter(u => !u.past).length, 0))} sub="Future dates in company news" />
          <Metric label="Registry readouts due" value={String(registryAhead.length)} sub={`${who === 'industry' ? 'Industry trials, primary' : 'Primary'} completion by end of ${new Date().getFullYear() + 1}`} />
          <Metric label="Last checked" value={fmtIST(news.run.completed_at).split(',')[0]} sub={`${news.run.ok} of ${news.run.with_pages} company sites read`} />
        </section>
        <section className="card" style={{ marginTop: 16 }}>
          <div className="toolbar">
            <input className="field" placeholder="Search title, trial ID or drug" value={q} onChange={e => setQ(e.target.value)} aria-label="Search news" />
            <select className="field" value={company} onChange={e => setCompany(e.target.value)} aria-label="Company"><option value="">All companies</option>{companies.map(c => <option key={c}>{c}</option>)}</select>
            <select className="field" value={impact} onChange={e => setImpact(e.target.value)} aria-label="Impact"><option value="">Any impact</option><option value="high">High impact</option><option value="medium">Medium impact</option><option value="low">Low impact</option></select>
            <select className="field" value={kind} onChange={e => setKind(e.target.value)} aria-label="Type"><option value="">All types</option>{kinds.map(k => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select>
            <span className="t-meta">{items.length} {items.length === 1 ? 'article' : 'articles'}</span>
            <button className="btn" style={{ marginLeft: 'auto' }} disabled={!items.length} onClick={() => downloadXlsx('fertility_news', ['Date', 'Company', 'Title', 'Summary', 'Impact', 'Why it matters', 'Type', 'Trials', 'Drugs', 'Coming up', 'Link'],
              items.map(i => [i.date || '', i.company, i.title, i.brief?.what ? [i.brief.what, ...i.brief.points].join(' • ') : i.summary, i.impact || '', i.impact_reason || '', i.kinds.join(', '), [...i.trial_ids, ...i.related_trial_ids].join('; '), i.drug_ids.map(d => drugsById.get(d)?.name || d).join('; '),
                i.upcoming.filter(u => !u.past).map(u => `${u.when}: ${u.text}`).join(' | '), i.url]), 'News')}><DownloadIcon /> Export Excel</button>
          </div>
          <div style={{ padding: '4px 20px 16px' }}>{items.length ? <NewsList items={items} drugsById={drugsById} limit={20} /> : <div className="note">No articles match.</div>}</div>
        </section>
        {(news.decks || []).length > 0 && <section className="card pad" style={{ marginTop: 16 }}>
          <Section title={`From investor presentations and reports (${deckViews.length})`}>
            <p className="t-meta" style={{ marginTop: 0 }}>Slide decks and annual or interim reports found on the companies’ investor pages. Only the lines that name a drug or trial in this database are shown, with the slide number; each links to the company’s own PDF.</p>
            {deckViews.length ? <DeckList views={deckViews} drugsById={drugsById} limit={6} /> : <div className="note">No presentation lines match.</div>}
          </Section>
        </section>}
        <div className="grid2" style={{ marginTop: 16 }}>
          <section className="card pad"><Section title="Coming up (company news)"><UpcomingList rows={companyAhead} /></Section></section>
          <section className="card pad"><Section title="Expected readouts (registries)" aside={<div className="segmented">{(['industry', 'all'] as const).map(k => <button key={k} className={who === k ? 'on' : ''} onClick={() => setWho(k)}>{k === 'industry' ? 'Industry' : 'All sponsors'}</button>)}</div>}><UpcomingList rows={registryAhead} showTrial /></Section>
            <p className="t-meta" style={{ marginBottom: 0 }}>Estimated primary completion dates of running trials, as the sponsors give them in the registries.</p></section>
        </div>
        <Abstracts />
      </>}
      <footer className="footer">Read nightly from the press-release and investor pages listed in the industry sheet. Each article links to the company’s own page.</footer>
    </main>
  </>;
}
