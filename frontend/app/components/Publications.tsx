'use client';

import { useEffect, useState } from 'react';
import { loadJson } from '../lib/data';
import { Section } from './ui';

type Paper = { pmid: string; title: string; authors: string[]; journal: string; date: string; sort: string; doi?: string | null; types: string[] };
type PubEntry = { checked: string; names: string[]; count_all: number; count_fertility: number; query_all: string; query_fertility: string };
type PubIndex = { drugs: Record<string, PubEntry> };

const pubmedSearch = (q: string) => `https://pubmed.ncbi.nlm.nih.gov/?term=${encodeURIComponent(q)}&sort=date`;

/** Newest fertility papers on PubMed that name the drug or one of its other names. */
export function Publications({ drugId, drugName }: { drugId: string; drugName: string }) {
  const [entry, setEntry] = useState<PubEntry | null | undefined>(undefined);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [shown, setShown] = useState(10);
  useEffect(() => {
    loadJson<PubIndex>('publications').then(ix => {
      const e = ix.drugs?.[drugId] || null;
      setEntry(e);
      if (e) loadJson<{ papers: Paper[] }>(`publications/${drugId}`).then(d => setPapers(d.papers || [])).catch(() => setPapers([]));
    }).catch(() => setEntry(null));
  }, [drugId]);
  if (entry === undefined) return null;
  return <section className="card pad" style={{ marginTop: 16 }} id="drug-publications">
    <Section title="Publications on PubMed" aside={entry ? <a href={pubmedSearch(entry.query_fertility)} target="_blank" rel="noreferrer" className="t-meta">See all {entry.count_fertility.toLocaleString()} on PubMed →</a> : undefined}>
      {!entry ? <div className="note">PubMed papers for {drugName} appear after the next nightly run.</div> : <>
        <p className="t-meta" style={{ marginTop: 0 }}>
          <strong>{entry.count_fertility.toLocaleString()}</strong> papers name {drugName} or its other names in a fertility context
          {' '}(<a href={pubmedSearch(entry.query_all)} target="_blank" rel="noreferrer">{entry.count_all.toLocaleString()} on all topics</a>).
          {' '}The newest {Math.min(papers.length, 50)} are listed; checked {entry.checked}.
          {entry.names.length > 1 && <> Names searched: {entry.names.join(', ')}.</>}
        </p>
        {papers.length === 0 ? <div className="note">No fertility papers found on PubMed for these names.</div> :
          <ol className="pubs">{papers.slice(0, shown).map(p => <li key={p.pmid}>
            <a className="pub-title" href={`https://pubmed.ncbi.nlm.nih.gov/${p.pmid}/`} target="_blank" rel="noreferrer">{p.title}</a>
            {p.types.map(t => <span key={t} className="tag pub-type">{t}</span>)}
            <div className="t-meta">{p.authors.join(', ')}{p.authors.length ? ' · ' : ''}<em>{p.journal}</em> · {p.date} · PMID {p.pmid}
              {p.doi && <> · <a href={`https://doi.org/${p.doi}`} target="_blank" rel="noreferrer">DOI</a></>}</div>
          </li>)}</ol>}
        {papers.length > shown && <button className="btn" onClick={() => setShown(s => s + 20)}>Show {Math.min(20, papers.length - shown)} more</button>}
      </>}
    </Section>
  </section>;
}
