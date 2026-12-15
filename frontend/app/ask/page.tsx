'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';
import { trialHref } from '../components/TrialDetail';
import { BarList, SearchIcon, TopBar } from '../components/ui';
import { EXAMPLES, enrollmentOf, findTrials, groupKey, mergeFollowUp, monthYear, parseQuestion, relaxations, sponsorGroupOf, startOf, writeAnswer, type Parsed } from '../lib/ask';
import { downloadXlsx } from '../lib/xlsx';
import { TRIAL_EXPORT_HEADERS, humanize, phaseLabel, trialExportRows, uniqueTrials, useCompanies, useDataset, usePersistentState } from '../lib/data';

const GROUP_WORDS: Record<string, string> = { phase: 'phase', status: 'status', sponsor: 'sponsor', country: 'country', drug: 'drug', year: 'start year', registry: 'registry', condition: 'condition', class: 'drug class' };
const SORT_WORDS: Record<string, string> = { newest: 'Newest first', oldest: 'Oldest first', largest: 'Largest first', smallest: 'Smallest first', ending: 'Finishing soonest', updated: 'Recently updated' };

export default function AskPage() {
  const { trials: allTrials, drugs, metadata, loading, error } = useDataset();
  const companies = useCompanies();
  const [thread, setThread] = usePersistentState<string[]>('ask.thread', []);
  const [draft, setDraft] = useState('');
  const [dropped, setDropped] = useState<string[]>([]);
  const trials = useMemo(() => uniqueTrials(allTrials), [allTrials]);
  const drugNames = useMemo(() => new Map(drugs.map(d => [d.id, d.name])), [drugs]);
  const drugClasses = useMemo(() => new Map(drugs.map(d => [d.id, d.cls || String(d.auto?.therapy_class?.value || '')])), [drugs]);
  const countries = useMemo(() => [...new Set(trials.flatMap(t => t.country_names))], [trials]);
  const data = useMemo(() => ({ drugs, companies: companies || [], countries, trials }), [drugs, companies, countries, trials]);
  const drugName = (id: string) => drugNames.get(id) || id;

  // The conversation: a follow-up ("and in India?") builds on the questions before it.
  const parsed: Parsed | null = useMemo(() => {
    if (!thread.length || !trials.length) return null;
    return thread.reduce<Parsed | null>((prev, q) => { const p = parseQuestion(q, data); return prev && p.followUp ? mergeFollowUp(prev, p) : p; }, null);
  }, [thread, data, trials.length]);
  const view: Parsed | null = parsed && {
    ...parsed,
    filters: parsed.filters.filter(f => !dropped.includes(f.kind + f.label)),
    text: parsed.text.filter(w => !dropped.includes('text' + w)),
    sort: dropped.includes('sort') ? null : parsed.sort,
    groupBy: dropped.includes('group') ? null : parsed.groupBy,
  };
  const { rows, textDropped } = useMemo(() => {
    if (!view) return { rows: [], textDropped: [] as string[] };
    let r = findTrials(view, trials);
    // Free words that rule everything out are set aside (and said so) when the rest of the question matched.
    if (!r.length && view.text.length && (view.filters.length || view.compare)) {
      const without = findTrials({ ...view, text: [] }, trials);
      if (without.length) return { rows: without, textDropped: view.text };
    }
    return { rows: r, textDropped: [] as string[] };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [parsed, dropped, trials]);
  const effective = view && textDropped.length ? { ...view, text: [] } : view;
  const answer = effective ? writeAnswer(effective, rows, { drugName, drugClass: id => drugClasses.get(id) || '', textDropped }) : null;
  const breakdown = useMemo(() => {
    if (!view?.groupBy) return [];
    const c = new Map<string, number>();
    rows.forEach(t => new Set(groupKey(t, view.groupBy!, { drugName, drugClass: id => drugClasses.get(id) || '' })).forEach(k => k && c.set(k, (c.get(k) || 0) + 1)));
    const label = (k: string) => view.groupBy === 'phase' ? phaseLabel([k]) : view.groupBy === 'status' ? humanize(k) : k;
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12).map(([k, v]) => ({ label: label(k), value: v }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, view?.groupBy, drugNames, drugClasses]);
  const near = view && !rows.length && view.filters.length > 1 ? relaxations(view, trials) : [];
  const shown = rows.slice(0, view?.limit || 50);

  const ask = (q: string) => {
    const text = q.trim(); if (!text) return;
    const isFollowUp = thread.length > 0 && parseQuestion(text, data).followUp;
    setThread(isFollowUp ? [...thread, text].slice(-6) : [text]);
    setDraft(''); setDropped([]);
  };
  const drop = (key: string) => setDropped(d => [...d, key]);
  const chips: Array<{ key: string; text: string }> = view ? [
    ...view.filters.map(f => ({ key: f.kind + f.label, text: `${humanize(f.kind)}: ${f.label}` })),
    ...view.text.filter(w => !textDropped.includes(w)).map(w => ({ key: 'text' + w, text: `Mentions: ${w}` })),
    ...(view.compare ? [{ key: 'compare', text: `Comparing: ${view.compare.items.map(i => i.label).join(' vs ')}` }] : []),
    ...(view.groupBy ? [{ key: 'group', text: `Grouped by ${GROUP_WORDS[view.groupBy]}` }] : []),
    ...(view.sort ? [{ key: 'sort', text: SORT_WORDS[view.sort] }] : []),
  ] : [];

  return <>
    <TopBar active="ask" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>Ask the tracker</h2>
        <p>Ask in your own words: about drugs, drug classes, companies, conditions, countries or regions, phases, dates, trial size or a trial ID. Spelling mistakes are fine, and you can ask a follow-up such as “and only in Egypt?”. The answer is worked out from the tracked trials, and every trial it used is listed below it.</p>
      </div>
      <section className="card pad">
        <form className="ask-form" onSubmit={e => { e.preventDefault(); ask(draft); }}>
          <label className="search ask-input"><SearchIcon /><input className="field" value={draft} onChange={e => setDraft(e.target.value)} placeholder={thread.length ? 'Ask a follow-up, e.g. “and only Phase 3?”, or a new question' : 'e.g. Which companies run the most recruiting PCOS trials in Europe?'} aria-label="Question" /></label>
          <button className="btn primary" type="submit" disabled={!draft.trim()}>Ask</button>
          {thread.length > 0 && <button className="btn" type="button" onClick={() => { setThread([]); setDropped([]); }}>New question</button>}
        </form>
        <div className="ask-examples">{EXAMPLES.map(x => <button key={x} className="chip" onClick={() => { setThread([]); ask(x); }}>{x}</button>)}</div>
      </section>

      {thread.length > 0 && <section className="card pad" style={{ marginTop: 16 }}>
        <div className="ask-thread">{thread.map((q, i) => <div key={i} className={i === thread.length - 1 ? 'ask-q current' : 'ask-q'}>{i > 0 && <span className="t-meta">then: </span>}“{q}”</div>)}</div>
        {loading || !answer ? <div className="ask-answer">Loading the data…</div> : <>
          <div className="ask-answer">{answer.sentences[0]}</div>
          {answer.sentences.length > 1 && <p className="ask-more">{answer.sentences.slice(1).join(' ')}</p>}
          {answer.highlight && <p><Link href={trialHref(answer.highlight.registry_id)}>Open {answer.highlight.registry_id} →</Link></p>}
          {parsed && parsed.corrections.length > 0 && <p className="t-meta">Read {parsed.corrections.map(c => `“${c.from}” as “${c.to}”`).join(', ')}.</p>}
          {chips.length > 0 && <div className="ask-understood"><span className="t-meta">Understood as:</span>
            {chips.map(c => <span key={c.key} className="chip">{c.text}{c.key !== 'compare' && <button className="linklike" aria-label={`Remove ${c.text}`} onClick={() => drop(c.key)}>×</button>}</span>)}</div>}
          {near.length > 0 && <div className="ask-understood"><span className="t-meta">Closest matches:</span>
            {near.map(n => <button key={n.drop.kind + n.drop.label} className="chip ask-try" onClick={() => drop(n.drop.kind + n.drop.label)}>without “{n.drop.label}”: {n.count} trial{n.count === 1 ? '' : 's'}</button>)}</div>}
          {parsed && parsed.unknown.length > 0 && (parsed.filters.length > 0 || parsed.text.length > 0) && <p className="t-meta">Not used: “{parsed.unknown.join('”, “')}”, which no tracked trial mentions.</p>}

          {view?.compare && <div style={{ overflowX: 'auto', marginTop: 14 }}><table className="mini">
            <thead><tr><th></th>{view.compare.items.map(i => <th key={i.label}>{i.label}</th>)}</tr></thead>
            <tbody>{([
              ['Trials', (r: typeof rows) => r.length.toLocaleString('en-IN')],
              ['Recruiting or about to start', (r: typeof rows) => r.filter(t => ['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION'].includes(t.status)).length],
              ['Phase 3 or 4', (r: typeof rows) => r.filter(t => t.phase.some(p => /[34]/.test(p))).length],
              ['Industry-sponsored', (r: typeof rows) => r.length ? `${Math.round(r.filter(t => sponsorGroupOf(t) === 'industry').length / r.length * 100)}%` : '—'],
              ['Main country', (r: typeof rows) => { const c = new Map<string, number>(); r.forEach(t => t.country_names.forEach(x => c.set(x, (c.get(x) || 0) + 1))); const top = [...c.entries()].sort((a, b) => b[1] - a[1])[0]; return top ? `${top[0]} (${top[1]})` : '—'; }],
              ['Main sponsor', (r: typeof rows) => { const c = new Map<string, number>(); r.forEach(t => c.set(t.sponsor, (c.get(t.sponsor) || 0) + 1)); const top = [...c.entries()].sort((a, b) => b[1] - a[1])[0]; return top ? `${top[0]} (${top[1]})` : '—'; }],
              ['Most recent start', (r: typeof rows) => { const s = r.map(startOf).filter(Boolean).sort().pop(); return s ? monthYear(s) : '—'; }],
            ] as Array<[string, (r: typeof rows) => string | number]>).map(([label, f]) => <tr key={label}><td className="t-meta">{label}</td>{view.compare!.items.map(i => <td key={i.label}>{f(rows.filter(i.test))}</td>)}</tr>)}</tbody>
          </table></div>}

          {breakdown.length > 0 && <div style={{ marginTop: 14 }}><div className="hero-label">By {GROUP_WORDS[view!.groupBy!]}</div><BarList data={breakdown} total={rows.length} max={12} /></div>}

          {rows.length > 0 && <>
            <div className="resultline" style={{ padding: '12px 0 4px' }}>
              <span className="t-meta">Trials used for this answer{rows.length > shown.length ? ` (first ${shown.length} of ${rows.length.toLocaleString('en-IN')} shown)` : ''}{view?.sort ? ` · ${SORT_WORDS[view.sort].toLowerCase()}` : view?.text.length ? ' · best matches first' : ''}</span>
              <button className="btn" onClick={() => downloadXlsx('ask_answer', TRIAL_EXPORT_HEADERS, trialExportRows(rows, drugNames), 'Answer')}>Export Excel</button>
            </div>
            <div style={{ overflowX: 'auto' }}><table className="mini">
              <thead><tr><th>Trial</th><th>Phase</th><th>Status</th><th>Sponsor</th><th>Start</th><th>Size</th><th>Countries</th></tr></thead>
              <tbody>{shown.map(t => <tr key={t.registry_id}>
                <td><Link href={trialHref(t.registry_id)}>{t.title}</Link><div className="t-meta mono">{t.registry_id}</div></td>
                <td className="nowrap">{phaseLabel(t.phase)}</td><td style={{ minWidth: 110 }}>{humanize(t.status)}</td><td>{t.sponsor}</td>
                <td className="nowrap">{monthYear(startOf(t)) || '—'}</td><td className="nowrap">{enrollmentOf(t)?.toLocaleString('en-IN') ?? '—'}</td>
                <td>{t.country_names.slice(0, 3).join(', ')}{t.country_names.length > 3 ? ` +${t.country_names.length - 3}` : ''}</td>
              </tr>)}</tbody></table></div>
          </>}
        </>}
      </section>}
      <footer className="footer">Answers come from the tracked fertility drug trials only (2015 onward). They are worked out in your browser from the published data, with no AI service, and no question leaves the page.</footer>
    </main>
  </>;
}
