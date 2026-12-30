'use client';

import Link from 'next/link';
import { Fragment, useState } from 'react';
import { fmtDate, type Programme } from '../lib/data';
import { ExternalIcon } from './ui';
import { displayTitle } from './News';

const KIND: Record<string, string> = { press: 'Press release', investor: 'Investor page', presentation: 'Investor deck', report: 'Company report' };

/** Where a mention came from: the release or deck, with its page. */
export function MentionSource({ m }: { m: { url: string; title: string; kind: string; page?: number; date: string | null } }) {
  return <a href={m.url} target="_blank" rel="noreferrer" className="t-meta">
    {KIND[m.kind] || 'Company source'}{m.page ? `, p. ${m.page}` : ''}{m.date ? ` · ${fmtDate(m.date)}` : ''} <ExternalIcon /></a>;
}

const PHASE_PILL: Record<string, string> = { 'Phase 1': 'blue', 'Phase 1/2': 'blue', 'Phase 2': 'violet', 'Phase 2/3': 'violet', 'Phase 3': 'green', 'Phase 4': 'green' };
const MILESTONE_PILL: Record<string, string> = { Results: 'green', Approval: 'green', 'Trial completed': 'green', 'First patient dosed': 'blue',
  'Enrolment complete': 'blue', Started: 'blue', 'IND / CTA': 'violet', Planned: 'amber' };

/** A mention as shown: no leading date, no capitalised headline stuck to the front. */
export function tidyMention(text: string): string { return tidy(text); }

function tidy(text: string): string {
  let t = text.replace(/^(?:[A-Z][a-z]+\.? \d{1,2},? \d{4}|\d{1,2} [A-Z][a-z]+ \d{4})\s*[-–—:]?\s*/, '');
  // "REPRONOVO ANNOUNCES … IMPLANTATION RPN-002 is an orally …": drop the headline, keep the sentence's subject
  const words = t.split(/\s+/);
  let n = 0;
  while (n < words.length && /^[A-Z0-9][A-Z0-9/&-]*[,:]?$/.test(words[n]) && (/[A-Z]/.test(words[n]) || /^\d+$/.test(words[n]))) n++;
  if (n >= 5 && n < words.length) t = words.slice(/^[a-z]/.test(words[n]) ? n - 1 : n).join(' ');
  return displayTitle(t);
}

/** The same sentence repeated in several releases is shown once, from the newest. */
function distinct<T extends { text: string }>(ms: T[]): T[] {
  const seen = new Set<string>();
  return ms.filter(m => { const k = tidy(m.text).toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 120); if (seen.has(k)) return false; seen.add(k); return true; });
}

/** Company-reported programmes: one row each, opening to the sentences they come from. */
export function ProgrammeTable({ programmes, showCompany = true }: { programmes: Programme[]; showCompany?: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!programmes.length) return <div className="note">No company-reported programmes yet.</div>;
  const cols = showCompany ? 7 : 6;
  return <div className="table-wrap"><table className="table prog-table">
    <colgroup><col className="c-prog" />{showCompany && <col className="c-company" />}<col className="c-ind" /><col className="c-phase" /><col className="c-mile" /><col className="c-reg" /><col className="c-open" /></colgroup>
    <thead><tr><th>Programme</th>{showCompany && <th>Company</th>}<th>Indication</th><th>Phase</th><th>Latest milestone</th><th>Registry</th><th aria-label="Details" /></tr></thead>
    <tbody>{programmes.map(p => {
      const isOpen = open === p.id;
      const ms = p.milestone;
      return <Fragment key={p.id}>
        <tr className={isOpen ? 'open' : ''} onClick={() => setOpen(isOpen ? null : p.id)} aria-expanded={isOpen}>
          <td data-label="Programme"><div className="prog-name">{p.name}</div>
            {p.undisclosed ? <span className="tag plain">Undisclosed class</span>
              : p.drug_names.length > 0 && !p.drug_names.includes(p.name) && <div className="t-meta">{p.drug_names.join(', ')}</div>}</td>
          {showCompany && <td className="prog-company" data-label="Company">{p.company}</td>}
          <td data-label="Indication">{p.indications.length ? <div className="prog-chips">{p.indications.map(i => <span key={i} className="chip small">{i}</span>)}</div> : <span className="t-meta">—</span>}</td>
          <td data-label="Phase">{p.phase ? <span className={`pill ${PHASE_PILL[p.phase] || ''}`}>{p.phase}</span> : <span className="t-meta">—</span>}</td>
          <td data-label="Latest milestone">{ms ? <><span className={`pill ${MILESTONE_PILL[ms.milestone] || ''}`}>{ms.milestone}</span>{ms.date && <div className="t-meta prog-date">{fmtDate(ms.date)}</div>}</>
            : <span className="t-meta">{p.latest.date ? `Last update ${fmtDate(p.latest.date)}` : '—'}</span>}</td>
          <td data-label="Registry">{p.registered_trial_ids.length
            ? <div className="prog-ids">{p.registered_trial_ids.slice(0, 2).map(t => <Link key={t} href={`/trial/?id=${encodeURIComponent(t)}`} onClick={e => e.stopPropagation()} className="id-chip">{t}</Link>)}</div>
            : <span className="tag warn-soft">Not in any registry</span>}
            {p.unregistered_results > 0 && <div className="t-meta prog-date">+ results without a trial ID</div>}</td>
          <td className="prog-chev"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ transform: isOpen ? 'rotate(180deg)' : undefined }}><path d="m6 9 6 6 6-6" /></svg></td>
        </tr>
        {isOpen && <tr className="static prog-detail-row"><td colSpan={cols}>
          <div className="prog-detail-title">What {p.company} has said about {p.name} ({distinct(p.mentions).length})</div>
          <ul className="prog-mentions">{distinct(p.mentions).map((m, i) => <li key={i}>
            <div className="prog-mention-tags">{m.milestone && <span className={`pill ${MILESTONE_PILL[m.milestone] || ''}`}>{m.milestone}</span>}
              {m.results && !m.trial_ids.length && <span className="tag warn-soft">Non-registered result</span>}</div>
            <p>{tidy(m.text)}</p>
            <MentionSource m={m} />
          </li>)}</ul>
        </td></tr>}
      </Fragment>;
    })}</tbody>
  </table></div>;
}
