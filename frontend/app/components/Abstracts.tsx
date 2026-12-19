'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { loadJson } from '../lib/data';
import { ExternalIcon, Section } from './ui';

type Abstract = { id: string; meeting: string; code: string; title: string; stage: string; trial: string; program: string; sponsor: string;
  population: string; finding: string; url: string; drug_ids: string[]; trial_ids: string[]; source?: string };
type AbstractData = { meetings: string[]; abstracts: Abstract[] };

/** Conference abstracts (ESHRE, ASRM …) that name this drug; without a drug, the whole feed (News page). */
export function Abstracts({ drugId, drugName }: { drugId?: string; drugName?: string }) {
  const [data, setData] = useState<AbstractData | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => { loadJson<AbstractData>('abstracts').then(setData).catch(() => setData(null)); }, []);
  const rows = (data?.abstracts || []).filter(a => !drugId || a.drug_ids.includes(drugId));
  const what = drugName || 'tracked fertility drugs';
  const meetings = [...new Set(rows.map(a => a.meeting).filter(Boolean))];
  return <section className="card pad" style={{ marginTop: 16 }} id={drugId ? 'drug-abstracts' : 'abstracts'}>
    <Section title={drugId ? 'Conference abstracts' : 'Conference abstracts (ESHRE, ASRM and other meetings)'} aside={rows.length ? <span className="t-meta">{meetings.join(' · ')}</span> : undefined}>
      {!rows.length ? <div className="note">No conference abstracts naming {what} have been added yet{data?.meetings.length ? ` (meetings covered: ${data.meetings.join(', ')})` : ''}. Abstracts from ESHRE, ASRM and other meetings are added from the abstracts sheet and from the meetings’ abstract books.</div> : <>
        <p className="t-meta" style={{ marginTop: 0 }}>{rows.length} {rows.length === 1 ? 'abstract' : 'abstracts'} naming {what}: clinical and preclinical work presented at a meeting.</p>
        <div style={{ overflowX: 'auto' }}><table className="table">
          <thead><tr><th>Abstract</th><th>Stage</th><th>Program / sponsor</th><th>Population</th><th>Finding</th></tr></thead>
          <tbody>{(all ? rows : rows.slice(0, 8)).map(a => <tr key={a.id} className="static">
            <td style={{ minWidth: 240 }}>{a.url ? <a href={a.url} target="_blank" rel="noreferrer"><strong>{a.title}</strong> <ExternalIcon /></a> : <strong>{a.title}</strong>}
              <div className="t-meta">{a.meeting}{a.code ? ` · ${a.code}` : ''}{a.source === 'abstract book' ? ' · from the abstract book' : ''}</div></td>
            <td style={{ minWidth: 120 }}>{a.stage || '—'}{a.trial && <div className="t-meta">{a.trial_ids.length ? a.trial_ids.map(t => <Link key={t} href={`/trial/?id=${encodeURIComponent(t)}`} className="mono">{t} </Link>) : a.trial}</div>}</td>
            <td style={{ minWidth: 140 }}>{a.program || '—'}{a.sponsor && <div className="t-meta">{a.sponsor}</div>}</td>
            <td style={{ minWidth: 140 }}>{a.population || '—'}</td>
            <td style={{ minWidth: 160 }}>{a.finding || '—'}</td>
          </tr>)}</tbody>
        </table></div>
        {rows.length > 8 && <button className="btn" onClick={() => setAll(v => !v)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
      </>}
    </Section>
  </section>;
}
