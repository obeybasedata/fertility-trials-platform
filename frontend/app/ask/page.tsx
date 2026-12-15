'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { trialHref } from '../components/TrialDetail';
import { BarList, SearchIcon, TopBar } from '../components/ui';
import { EXAMPLES, groupKey, parseQuestion } from '../lib/ask';
import { downloadXlsx } from '../lib/xlsx';
import { TRIAL_EXPORT_HEADERS, humanize, phaseLabel, trialExportRows, uniqueTrials, useCompanies, useDataset, usePersistentState } from '../lib/data';

export default function AskPage() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const companies = useCompanies();
  const [question, setQuestion] = usePersistentState('ask.question', '');
  const [draft, setDraft] = useState(question);
  const [dropped, setDropped] = useState<string[]>([]);
  const drugNames = useMemo(() => new Map(drugs.map(d => [d.id, d.name])), [drugs]);
  const countries = useMemo(() => [...new Set(trials.flatMap(t => t.country_names))], [trials]);
  const parsed = useMemo(() => question ? parseQuestion(question, { drugs, companies: companies || [], countries }) : null, [question, drugs, companies, countries]);
  const filters = (parsed?.filters || []).filter(f => !dropped.includes(f.kind + f.label));
  const matches = useMemo(() => uniqueTrials(trials).filter(t => filters.every(f => f.test(t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [trials, parsed, dropped]);
  const breakdown = useMemo(() => {
    if (!parsed?.groupBy) return [];
    const c = new Map<string, number>();
    matches.forEach(t => new Set(groupKey(t, parsed.groupBy!, id => drugNames.get(id) || id)).forEach(k => c.set(k, (c.get(k) || 0) + 1)));
    const label = (k: string) => parsed.groupBy === 'phase' ? phaseLabel([k]) : parsed.groupBy === 'status' ? humanize(k) : k;
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12).map(([k, v]) => ({ label: label(k), value: v }));
  }, [matches, parsed, drugNames]);
  const ask = (q: string) => { setDraft(q); setQuestion(q.trim()); setDropped([]); };
  const sentence = parsed && filters.length
    ? `${matches.length.toLocaleString('en-IN')} trial${matches.length === 1 ? '' : 's'} match: ${filters.map(f => f.label).join(' · ')}.`
    : parsed ? 'I could not find anything in the question to filter on.' : '';
  const recruiting = matches.filter(t => ['RECRUITING', 'NOT_YET_RECRUITING'].includes(t.status)).length;

  return <>
    <TopBar active="ask" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Ask the tracker</h2>
        <p>Ask in plain English about drugs, companies, phases, countries, conditions or dates. The answer is worked out from the tracked trials, and every trial it used is listed below so you can check it.</p>
      </div>
      <section className="card pad">
        <form className="ask-form" onSubmit={e => { e.preventDefault(); ask(draft); }}>
          <label className="search ask-input"><SearchIcon /><input className="field" value={draft} onChange={e => setDraft(e.target.value)} placeholder="e.g. How many Phase 3 letrozole trials are recruiting in India?" aria-label="Question" /></label>
          <button className="btn primary" type="submit" disabled={!draft.trim()}>Ask</button>
        </form>
        <div className="ask-examples">{EXAMPLES.map(x => <button key={x} className="chip" onClick={() => ask(x)}>{x}</button>)}</div>
      </section>

      {parsed && <section className="card pad" style={{ marginTop: 16 }}>
        <div className="ask-answer">{loading ? 'Loading the data…' : sentence}
          {filters.length > 0 && !loading && recruiting > 0 && !filters.some(f => f.kind === 'status') && <span className="t-meta"> {recruiting} of them {recruiting === 1 ? 'is' : 'are'} recruiting or about to start.</span>}</div>
        {filters.length > 0 && <div className="ask-understood"><span className="t-meta">Understood as:</span>
          {filters.map(f => <span key={f.kind + f.label} className="chip">{humanize(f.kind)}: {f.label}<button className="linklike" aria-label={`Remove ${f.label}`} onClick={() => setDropped(d => [...d, f.kind + f.label])}>×</button></span>)}</div>}
        {filters.length > 0 && matches.length === 0 && !loading && <p className="t-meta">No tracked trial matches all of these together. Remove one with × to widen the search.</p>}
        {parsed.unknown.length > 0 && <p className="t-meta">Not used: “{parsed.unknown.join('”, “')}”. Try a drug, company, country, phase, condition or year.</p>}

        {breakdown.length > 0 && <div style={{ marginTop: 14 }}><div className="hero-label">By {parsed.groupBy}</div><BarList data={breakdown} total={matches.length} /></div>}

        {filters.length > 0 && matches.length > 0 && <>
          <div className="resultline" style={{ padding: '12px 0 4px' }}>
            <span className="t-meta">Trials used for this answer{matches.length > 50 ? ' (first 50 shown)' : ''}</span>
            <button className="btn" onClick={() => downloadXlsx('ask_answer', TRIAL_EXPORT_HEADERS, trialExportRows(matches, drugNames), 'Answer')}>Export Excel</button>
          </div>
          <div style={{ overflowX: 'auto' }}><table className="mini">
            <thead><tr><th>Trial</th><th>Phase</th><th>Status</th><th>Sponsor</th><th>Countries</th></tr></thead>
            <tbody>{matches.slice(0, 50).map(t => <tr key={t.registry_id}>
              <td><Link href={trialHref(t.registry_id)}>{t.title}</Link><div className="t-meta mono">{t.registry_id}</div></td>
              <td className="nowrap">{phaseLabel(t.phase)}</td><td style={{ minWidth: 110 }}>{humanize(t.status)}</td><td>{t.sponsor}</td>
              <td>{t.country_names.slice(0, 3).join(', ')}{t.country_names.length > 3 ? ` +${t.country_names.length - 3}` : ''}</td>
            </tr>)}</tbody></table></div>
        </>}
      </section>}
      <footer className="footer">Answers come from the tracked fertility drug trials only (2015 onward), worked out by rules in your browser; no data leaves the page.</footer>
    </main>
  </>;
}
