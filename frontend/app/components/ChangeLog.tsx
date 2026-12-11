'use client';

import { useState } from 'react';
import type { ReactNode } from 'react';
import type { FieldChange, HistoryItem } from '../lib/data';

/* ---------- Word-level difference for long texts ---------- */
type Op = { t: 'same' | 'del' | 'ins'; w: string };

function wordDiff(a: string, b: string): Op[] | null {
  const A = a.split(/(\s+)/).filter(Boolean), B = b.split(/(\s+)/).filter(Boolean);
  // Trim the common start and end first: most edits touch a small part of a long text.
  let start = 0;
  while (start < A.length && start < B.length && A[start] === B[start]) start++;
  let endA = A.length, endB = B.length;
  while (endA > start && endB > start && A[endA - 1] === B[endB - 1]) { endA--; endB--; }
  const a2 = A.slice(start, endA), b2 = B.slice(start, endB);
  if (a2.length * b2.length > 2_000_000) return null;
  const n = a2.length, m = b2.length;
  const dp: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = a2[i] === b2[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const mid: Op[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a2[i] === b2[j]) { mid.push({ t: 'same', w: a2[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) mid.push({ t: 'del', w: a2[i++] });
    else mid.push({ t: 'ins', w: b2[j++] });
  }
  while (i < n) mid.push({ t: 'del', w: a2[i++] });
  while (j < m) mid.push({ t: 'ins', w: b2[j++] });
  return [...A.slice(0, start).map(w => ({ t: 'same' as const, w })), ...mid, ...A.slice(endA).map(w => ({ t: 'same' as const, w }))];
}

/** Changed words highlighted, unchanged stretches shortened to a few words of context. */
function InlineDiff({ before, after }: { before: string; after: string }) {
  const ops = wordDiff(before, after);
  if (!ops) return <div className="chg-text"><div><span className="chg-tag old">Before</span>{before}</div><div><span className="chg-tag new">After</span>{after}</div></div>;
  const CONTEXT = 12;
  const out: ReactNode[] = [];
  let k = 0;
  for (let i = 0; i < ops.length;) {
    if (ops[i].t !== 'same') {
      const t = ops[i].t; let text = '';
      while (i < ops.length && ops[i].t === t) text += ops[i++].w;
      out.push(<span key={k++} className={t === 'del' ? 'w-del' : 'w-ins'}>{text}</span>);
      continue;
    }
    let j = i; while (j < ops.length && ops[j].t === 'same') j++;
    const run = ops.slice(i, j).map(o => o.w);
    const words = run.filter(w => w.trim()).length;
    if (words > CONTEXT * 2 + 4) {
      const head = i === 0 ? [] : takeWords(run, CONTEXT);
      const tail = j === ops.length ? [] : takeWords([...run].reverse(), CONTEXT).reverse();
      out.push(<span key={k++}>{head.join('')}</span>, <span key={k++} className="w-gap"> … </span>, <span key={k++}>{tail.join('')}</span>);
    } else out.push(<span key={k++}>{run.join('')}</span>);
    i = j;
  }
  return <div className="chg-inline">{out}</div>;
}
function takeWords(tokens: string[], n: number): string[] {
  const out: string[] = []; let c = 0;
  for (const t of tokens) { if (c >= n) break; out.push(t); if (t.trim()) c++; }
  return out;
}

/* ---------- One change ---------- */
function ChangeRow({ d }: { d: FieldChange }) {
  const [full, setFull] = useState(false);
  const kind = d.kind || (d.before === d.after ? 'unknown' : Math.max(d.before.length, d.after.length) > 140 ? 'text' : 'value');
  return <div className="chg-row">
    <div className="chg-label">{d.label}</div>
    <div className="chg-body">
      {kind === 'value' && <div className="chg-value"><span className="chg-old">{d.before}</span><span className="chg-arrow">→</span><span className="chg-new">{d.after}</span></div>}
      {kind === 'list' && <div className="chg-list">
        {(d.added || []).map(x => <span key={'+' + x} className="chg-chip add">+ {x}</span>)}
        {(d.removed || []).map(x => <span key={'-' + x} className="chg-chip rem">− {x}</span>)}
      </div>}
      {kind === 'text' && <>
        {full ? <div className="chg-text"><div><span className="chg-tag old">Before</span>{d.before}</div><div><span className="chg-tag new">After</span>{d.after}</div></div>
          : <InlineDiff before={d.before} after={d.after} />}
        <button className="linklike" onClick={() => setFull(v => !v)}>{full ? 'Show only the changed words' : 'Show full before / after'}</button>
      </>}
      {kind === 'unknown' && <div className="t-meta">Changed in a part of the record that the older log format did not keep. Later changes show the exact words.</div>}
    </div>
  </div>;
}

/** All changes of one history entry, grouped: key details first, then the registry record. */
export function ChangeDetails({ diff, limit }: { diff: FieldChange[]; limit?: number }) {
  const shown = limit ? diff.slice(0, limit) : diff;
  const sections = new Map<string, FieldChange[]>();
  shown.forEach(d => { const s = d.section || 'Changes'; if (!sections.has(s)) sections.set(s, []); sections.get(s)!.push(d); });
  const order = ['Key details', 'Registry record', 'Changes'];
  return <div className="chg">
    {[...sections.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0])).map(([s, rows]) => <div key={s} className="chg-section">
      {sections.size > 1 && <div className="chg-section-title">{s}</div>}
      {rows.map((d, i) => <ChangeRow key={i} d={d} />)}
    </div>)}
    {limit && diff.length > limit && <div className="t-meta">{diff.length - limit} more change{diff.length - limit === 1 ? '' : 's'} on the trial&apos;s history page.</div>}
  </div>;
}

/** One-line description of an entry ("Status: Recruiting → Completed · Countries: 1 added"). */
export function changeSummary(h: HistoryItem, diff: FieldChange[]): string {
  if (h.summary) return h.summary;
  const parts = diff.slice(0, 3).map(d => {
    if (d.kind === 'list') return `${d.label}: ${[d.added?.length ? `${d.added.length} added` : '', d.removed?.length ? `${d.removed.length} removed` : ''].filter(Boolean).join(', ')}`;
    if ((d.kind === 'value' || (!d.kind && Math.max(d.before.length, d.after.length) <= 60)) && d.before !== d.after) return `${d.label}: ${d.before} → ${d.after}`;
    return `${d.label} edited`;
  });
  if (diff.length > 3) parts.push(`+${diff.length - 3} more`);
  return parts.join(' · ');
}
