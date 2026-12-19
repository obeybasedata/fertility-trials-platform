'use client';

import Link from 'next/link';
import { useState } from 'react';
import type { DeckView, Drug, NewsItem, UpcomingRow } from '../lib/data';
import { drugHref, fmtDate } from '../lib/data';
import { ExternalIcon } from './ui';

export const KIND_LABEL: Record<string, string> = {
  results: 'Results', regulatory: 'Regulatory', launch: 'Launch', trial: 'Trial update',
  partnership: 'Partnership', conference: 'Conference', business: 'Business', news: 'News',
};

const trialHref = (id: string) => `/trial/?id=${encodeURIComponent(id)}`;

function host(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return ''; }
}

/** Why the article is shown here, in plain words. */
function reason(item: NewsItem, context: { trialIds?: Set<string>; drugId?: string }, drugsById: Map<string, Drug>): string {
  const how = item.trial_how || {};
  const named = item.trial_ids.filter(t => !context.trialIds || context.trialIds.has(t));
  const viaDrug = named.filter(t => how[t]?.startsWith('trial drug '));
  if (viaDrug.length && viaDrug.length === named.length) return `About ${how[viaDrug[0]].replace('trial drug ', '')}, the drug studied in ${context.trialIds ? 'this trial' : viaDrug.join(', ')}`;
  if (named.length) return `Names this trial (${named.map(t => how[t]?.startsWith('trial name') ? how[t].replace('trial name ', '') : t).join(', ')})`;
  const terms = item.drug_terms || {};
  const drugs = context.drugId ? [context.drugId] : item.drug_ids;
  const words = drugs.map(d => terms[d] ? `${drugsById.get(d)?.name || d}${terms[d].toLowerCase() !== (drugsById.get(d)?.name || '').toLowerCase() ? ` (as “${terms[d]}”)` : ''}` : drugsById.get(d)?.name || d);
  if (context.trialIds) return `About ${words.join(', ')}, studied in this trial by ${item.company}`;
  return `Mentions ${words.join(', ')}`;
}

export function NewsList({ items, drugsById, trialIds, drugId, limit = 6, onHide }: {
  items: NewsItem[]; drugsById: Map<string, Drug>; trialIds?: Set<string>; drugId?: string; limit?: number; onHide?: (item: NewsItem) => void;
}) {
  const [all, setAll] = useState(false);
  const [reading, setReading] = useState<string | null>(null);
  const shown = all ? items : items.slice(0, limit);
  return <div className="news-list">
    {shown.map(item => <article key={item.id} className="news-item">
      <div className="news-meta">
        <span className="news-date">{item.date ? fmtDate(item.date) : 'Date not given'}</span>
        <span className="news-company">{item.company}</span>
        {item.impact && <span className={`impact i-${item.impact}`} title={item.impact_reason}>{item.impact === 'high' ? 'High impact' : item.impact === 'medium' ? 'Medium impact' : 'Low impact'}</span>}
        {item.kinds.map(k => <span key={k} className={`tag news-kind k-${k}`}>{KIND_LABEL[k] || k}</span>)}
        {item.source === 'investor' && <span className="tag plain">Investor page</span>}
        {item.translated && <span className="tag plain" title={`Translated to English automatically. Original headline: ${item.original_title || ''}`}>Translated</span>}
        {item.headline_only && <span className="tag plain" title={`The release page could not be read (${item.headline_only}); it is tried again on the next runs`}>Headline only</span>}
        {item.source === 'newswire' && <span className="tag plain">{/globenewswire\.com/.test(item.url) ? 'via GlobeNewswire' : 'Newswire'}</span>}
      </div>
      <a className="news-title" href={item.url} target="_blank" rel="noreferrer">{item.title} <ExternalIcon /></a>
      {item.brief?.what ? <div className="news-brief">
        <p className="news-what">{item.brief.what}</p>
        {item.brief.points.length > 0 && <ul>{item.brief.points.map((p, i) => <li key={i}>{p}</li>)}</ul>}
      </div> : item.summary && <p className="news-summary">{item.summary.length > 260 ? item.summary.slice(0, 260) + '…' : item.summary}</p>}
      <div className="news-actions">
        {item.full?.length
          ? <button className="news-more linklike" aria-expanded={reading === item.id} onClick={() => setReading(reading === item.id ? null : item.id)}>{reading === item.id ? 'Hide full article' : 'Read full article'}</button>
          : <a className="news-more" href={item.url} target="_blank" rel="noreferrer">Read full article on {host(item.url)} <ExternalIcon /></a>}
      </div>
      {reading === item.id && item.full && <div className="news-full">
        {item.full.map((p, i) => p.h ? <h4 key={i}>{p.t}</h4> : <p key={i}>{p.t}</p>)}
        <p className="t-meta news-full-source">Press release published by {item.company}{item.date ? ` on ${fmtDate(item.date)}` : ''}{/globenewswire\.com/.test(item.url) ? ', distributed by GlobeNewswire' : ''}. Original: <a href={item.url} target="_blank" rel="noreferrer">{host(item.url)} <ExternalIcon /></a></p>
        <button className="linklike news-more" onClick={() => setReading(null)}>Hide full article</button>
      </div>}
      <div className="news-why">
        <span>{item.impact_reason ? <><strong>Why it matters:</strong> {item.impact_reason}. </> : null}{reason(item, { trialIds, drugId }, drugsById)}</span>
        {!drugId && item.drug_ids.filter(d => drugsById.has(d)).map(d => <Link key={d} href={drugHref(d)} className="drug-chip">{drugsById.get(d)!.name}</Link>)}
        {!trialIds && item.trial_ids.map(t => <Link key={t} href={trialHref(t)} className="mono news-trial">{t}</Link>)}
        <span className="news-host">{host(item.url)}</span>
        {onHide && <button className="linklike danger" onClick={() => onHide(item)}>{item.found_at === 'editor' ? 'Remove' : 'Hide'}</button>}
      </div>
      {item.upcoming.filter(u => !u.past).length > 0 && <ul className="news-ahead">
        {item.upcoming.filter(u => !u.past).map((u, i) => <li key={i}><span className="when">{u.when}</span>{u.text}</li>)}
      </ul>}
    </article>)}
    {items.length > limit && <button className="btn" onClick={() => setAll(v => !v)}>{all ? 'Show fewer' : `Show all ${items.length} articles`}</button>}
  </div>;
}

export function UpcomingList({ rows, showTrial = false, limit = 8, onHide }: { rows: UpcomingRow[]; showTrial?: boolean; limit?: number; onHide?: (row: UpcomingRow) => void }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return <div className="note">No upcoming dates are known yet.</div>;
  const shown = all ? rows : rows.slice(0, limit);
  return <>
    <ol className="upcoming">
      {shown.map(r => <li key={r.key}>
        <span className="when">{r.when}</span>
        <span className="what">
          {r.source === 'company' && r.deck ? <>
            <span className="src company">{r.deck.company} investor slides</span>{r.text}{' '}
            <a href={`${r.deck.url}#page=${r.deck.page}`} target="_blank" rel="noreferrer" className="t-meta">slide {r.deck.page}</a>
          </> : r.source === 'editor' ? <>
            <span className="src editor">Added by editor</span>{r.text}{' '}
            {r.link?.url && <a href={r.link.url} target="_blank" rel="noreferrer" className="t-meta">{r.link.label || 'source'}</a>}
          </> : r.source === 'company' && r.item ? <>
            <span className="src company">{r.item.company} said</span>{r.text}{' '}
            <a href={r.item.url} target="_blank" rel="noreferrer" className="t-meta">source</a>
          </> : <>
            <span className="src registry">{r.estimated ? 'Registry estimate' : 'Registry'}</span>{r.text}
            {showTrial && r.trialId && <> · <Link href={trialHref(r.trialId)} className="mono">{r.trialId}</Link></>}
          </>}
          {onHide && <> <button className="linklike danger" onClick={() => onHide(r)}>Hide</button></>}
        </span>
      </li>)}
    </ol>
    {rows.length > limit && <button className="btn" style={{ marginTop: 8 }} onClick={() => setAll(v => !v)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
  </>;
}

/** Lines from companies' investor presentations: the slide's own words, its number and a link to the deck. */
export function DeckList({ views, drugsById, showLinks = true, limit = 4 }: { views: DeckView[]; drugsById: Map<string, Drug>; showLinks?: boolean; limit?: number }) {
  const [all, setAll] = useState(false);
  if (!views.length) return null;
  const shown = all ? views : views.slice(0, limit);
  return <div className="news-list">
    {shown.map(({ deck, facts }) => <article key={deck.id} className="news-item">
      <div className="news-meta">
        <span className="news-date">{deck.date ? fmtDate(deck.date) : 'Date not given'}</span>
        <span className="news-company">{deck.company}</span>
        <span className="tag plain">{deck.kind === 'report' ? 'Company report' : 'Investor presentation'}</span>
      </div>
      <a className="news-title" href={deck.url} target="_blank" rel="noreferrer">{deck.title} <ExternalIcon /></a>
      <ul className="deck-facts">
        {facts.map((f, i) => <li key={i}>
          <a className="t-meta mono deck-page" href={`${deck.url}#page=${f.page}`} target="_blank" rel="noreferrer" title="Open the PDF at this page">{deck.kind === 'report' ? 'Page' : 'Slide'} {f.page}</a>
          <span>{f.text}</span>
          {f.phase && <span className="tag plain">{f.phase}</span>}
          {(f.upcoming || []).map((u, n) => <span key={n} className="tag deck-when">{u.when}</span>)}
          {showLinks && f.drug_ids.filter(d => drugsById.has(d)).map(d => <Link key={d} href={drugHref(d)} className="drug-chip">{drugsById.get(d)!.name}</Link>)}
          {showLinks && f.trial_ids.map(t => <Link key={t} href={trialHref(t)} className="mono news-trial">{t}</Link>)}
        </li>)}
      </ul>
      <div className="news-why"><span className="t-meta">Read from the {deck.kind === 'report' ? 'report' : 'deck'}’s text ({deck.pages} {deck.kind === 'report' ? 'pages' : 'slides'}{deck.image_pages ? `, ${deck.image_pages} with no text that could not be read` : ''}). Only lines naming a tracked drug or trial are shown; open the PDF for the full page.</span></div>
    </article>)}
    {views.length > limit && <button className="btn" onClick={() => setAll(v => !v)}>{all ? 'Show fewer' : `Show all ${views.length} documents`}</button>}
  </div>;
}
