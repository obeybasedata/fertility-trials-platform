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

/** Company-reported programmes: one row each, opening to the sentences they come from. */
export function ProgrammeTable({ programmes, showCompany = true }: { programmes: Programme[]; showCompany?: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!programmes.length) return <div className="note">No company-reported programmes yet.</div>;
  return <div className="table-wrap"><table className="tbl prog-table">
    <thead><tr><th>Programme</th>{showCompany && <th>Company</th>}<th>Indication</th><th>Phase</th><th>Latest milestone</th><th>Registry</th></tr></thead>
    <tbody>{programmes.map(p => <Fragment key={p.id}>
      <tr className="clickable" onClick={() => setOpen(open === p.id ? null : p.id)} aria-expanded={open === p.id}>
        <td><strong>{p.name}</strong>{p.undisclosed && <span className="tag plain" title="The company does not name the drug or its class">Undisclosed</span>}
          {p.drug_names.length > 0 && !p.drug_names.includes(p.name) && <div className="t-meta">{p.drug_names.join(', ')}</div>}</td>
        {showCompany && <td>{p.company}</td>}
        <td>{p.indications.join(', ') || '—'}</td>
        <td>{p.phase || '—'}</td>
        <td>{p.milestone ? <>{p.milestone.milestone}<div className="t-meta">{p.milestone.date ? fmtDate(p.milestone.date) : ''}</div></> : <span className="t-meta">{p.latest.date ? `Update ${fmtDate(p.latest.date)}` : '—'}</span>}</td>
        <td>{p.registered_trial_ids.length
          ? <span className="reg-yes">{p.registered_trial_ids.slice(0, 2).map(t => <Link key={t} href={`/trial/?id=${encodeURIComponent(t)}`} onClick={e => e.stopPropagation()} className="mono">{t}</Link>)}</span>
          : <span className="tag warn-soft">Not in any registry</span>}
          {p.unregistered_results > 0 && <div className="t-meta">Results without a trial ID</div>}</td>
      </tr>
      {open === p.id && <tr className="static"><td colSpan={showCompany ? 6 : 5} className="prog-detail">
        <ul>{p.mentions.map((m, i) => <li key={i}>
          <span className="prog-line">{m.milestone && <span className="tag plain">{m.milestone}</span>}{m.results && !m.trial_ids.length && <span className="tag warn-soft">Non-registered result</span>} {displayTitle(m.text)}</span>
          <div><MentionSource m={m} /></div></li>)}</ul>
      </td></tr>}
    </Fragment>)}</tbody>
  </table></div>;
}
