'use client';

/**
 * Manual edits made by people on the drug pages (or directly in the Supabase database):
 * who changed what, with the old and the new value. Read from the Supabase table edit_log,
 * which only signed-in editors can read.
 */
import Link from 'next/link';
import { useMemo } from 'react';
import type { Drug } from '../lib/data';
import { PAGE_SIZE as PAGE, drugHref, fmtIST, usePersistentState } from '../lib/data';
import { FIELD_LABELS, SECTION_CHECKS } from '../lib/drugmeta';
import { isRemoved, useEditLog, useEditing, valueText } from '../lib/editing';
import type { LogEntry } from '../lib/editing';
import { downloadXlsx } from '../lib/xlsx';
import { DownloadIcon, Pager, SearchIcon } from './ui';

const DAY = 86400000;
const PERIODS: Array<[string, string, number]> = [['7', 'Last 7 days', 7], ['30', 'Last 30 days', 30], ['90', 'Last 90 days', 90], ['all', 'All time', 0]];
const ACTIONS: Record<string, string> = {
  edit: 'Edited', remove: 'Removed', reset: 'Reset to automatic value', hide: 'Hid', restore: 'Restored',
  verify: 'Marked verified', needs_fix: 'Marked “needs correction”', clear_check: 'Cleared check mark',
  add: 'Added', change: 'Changed in database', delete: 'Deleted in database',
};
const ITEM_NAMES: Record<string, string> = { milestone: 'Milestone', result: 'Result', trial: 'Trial', news: 'News item', upcoming: 'Upcoming event' };
const LABELS: Record<string, string> = { ...FIELD_LABELS, ...Object.fromEntries(SECTION_CHECKS) };

/** Plain-words name of what was changed: "Regulatory status", "Cross-check · Milestones", "Trial NCT01234567". */
export function logField(e: LogEntry): string {
  if (e.item_kind) return ITEM_NAMES[e.item_kind] || e.item_kind;
  const f = e.field;
  if (f.startsWith('check:')) return `Cross-check · ${LABELS[f.slice(6)] || f.slice(6)}`;
  if (f.startsWith('hide:trial:')) return `Trial ${f.slice(11)}`;
  if (f.startsWith('hide:news:')) return 'News item';
  if (f.startsWith('hide:up:')) return 'Upcoming event';
  return LABELS[f] || f;
}

function itemText(v: unknown): string {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return valueText(v);
  const d = v as Record<string, unknown>;
  const main = d.title || d.text || d.endpoint || d.id || d.trial;
  const extra = [d.label || d.when || d.date, d.result].filter(Boolean).join(' · ');
  return main ? `${main}${extra ? ` (${extra})` : ''}` : valueText(v);
}

/** Old and new value as short text. */
export function logValues(e: LogEntry): [string, string] {
  const f = e.field;
  const show = (v: unknown): string => {
    if (v === null || v === undefined) return '—';
    if (isRemoved(v)) return '(removed)';
    if (e.item_kind) return itemText(v);
    if (f.startsWith('check:')) {
      const c = v as { status?: string; note?: string };
      return `${c.status === 'verified' ? 'Verified' : c.status === 'needs_fix' ? 'Needs correction' : valueText(v)}${c.note ? ` — ${c.note}` : ''}`;
    }
    if (f.startsWith('hide:')) return v === true ? 'Hidden' : 'Shown';
    return valueText(v);
  };
  if (e.item_kind && (e.action === 'hide' || e.action === 'restore')) {
    const what = itemText(e.after);
    return e.action === 'hide' ? [`Shown: ${what}`, 'Hidden'] : [`Hidden: ${what}`, 'Shown'];
  }
  if (f.startsWith('hide:') && !e.item_kind) {
    const what = e.note || f.split(':').slice(2).join(':');
    return [e.action === 'hide' ? `Shown: ${what}` : `Hidden: ${what}`, e.action === 'hide' ? 'Hidden' : 'Shown'];
  }
  return [show(e.before), show(e.after)];
}

const clip = (s: string, n = 220) => (s.length > n ? `${s.slice(0, n)}…` : s);

export function ManualEdits({ drugs }: { drugs: Drug[] }) {
  const ed = useEditing();
  const { log, error } = useEditLog(ed.isEditor);
  const [query, setQuery] = usePersistentState('manual.query', '');
  const [period, setPeriod] = usePersistentState('manual.period', '30');
  const [editor, setEditor] = usePersistentState('manual.editor', '');
  const [action, setAction] = usePersistentState('manual.action', '');
  const [page, setPage] = usePersistentState('manual.page', 0);
  const names = useMemo(() => new Map(drugs.map(d => [d.id, d.name])), [drugs]);
  const editors = useMemo(() => [...new Set((log || []).map(e => e.editor))].sort(), [log]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const days = PERIODS.find(p => p[0] === period)?.[2] || 0;
    const since = Date.now() - days * DAY;
    return (log || []).filter(e => (!days || new Date(e.at).getTime() >= since)
      && (!editor || e.editor === editor) && (!action || e.action === action)
      && (!q || `${names.get(e.drug_id) || e.drug_id} ${e.drug_id} ${logField(e)} ${e.editor} ${logValues(e).join(' ')} ${e.note || ''}`.toLowerCase().includes(q)));
  }, [log, query, period, editor, action, names]);

  if (!ed.configured) return <div className="empty"><strong>On-site editing is not set up</strong>Manual edits are recorded once the Supabase connection is configured.</div>;
  if (!ed.ready) return <div className="empty">Loading…</div>;
  if (!ed.email) return <div className="empty"><strong>Sign in to see manual edits</strong>The record of who changed what on the drug pages is visible to editors only. Use “Sign in” at the top of the page.</div>;
  if (!ed.isEditor) return <div className="empty"><strong>Editors only</strong>Your account ({ed.email}) can follow trials but is not an editor, so the edit record is not shown.</div>;

  const reset = () => setPage(0);
  const rows = filtered.slice(page * PAGE, (page + 1) * PAGE);
  const exportXlsx = () => downloadXlsx('manual_edits',
    ['When (IST)', 'Who', 'Made in', 'Drug', 'Drug ID', 'What', 'Action', 'Before', 'After', 'Note'],
    filtered.map(e => { const [b, a] = logValues(e); return [fmtIST(e.at), e.editor, e.source === 'database' ? 'Supabase database' : 'Website', names.get(e.drug_id) || e.drug_id, e.drug_id, logField(e), ACTIONS[e.action] || e.action, b, a, e.note || '']; }),
    'Manual edits');
  let lastDay = '';
  return <>
    <div className="toolbar" style={{ marginTop: 12 }}>
      <label className="search"><SearchIcon /><input className="field" placeholder="Search by drug, field, person or value" value={query} onChange={ev => { setQuery(ev.target.value); reset(); }} /></label>
      <select className="field" value={period} onChange={ev => { setPeriod(ev.target.value); reset(); }} aria-label="Period">
        {PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <select className="field" value={editor} onChange={ev => { setEditor(ev.target.value); reset(); }} aria-label="Who">
        <option value="">Everyone</option>{editors.map(x => <option key={x}>{x}</option>)}
      </select>
      <select className="field" value={action} onChange={ev => { setAction(ev.target.value); reset(); }} aria-label="Kind of edit">
        <option value="">Any kind of edit</option>{Object.entries(ACTIONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
    </div>
    {error && <div className="note" style={{ margin: '12px 0' }}>{error}</div>}
    <div className="resultline">
      <span>{log === null ? 'Loading manual edits…' : `${filtered.length.toLocaleString('en-IN')} manual edit${filtered.length === 1 ? '' : 's'}`}</span>
      <button className="btn" onClick={exportXlsx} disabled={!filtered.length}><DownloadIcon /> Export Excel</button>
    </div>
    {log !== null && !filtered.length && !error && <div className="empty"><strong>No manual edits in this view</strong>Edits made on drug pages appear here straight away, with the name of the person who made them.</div>}
    {rows.length > 0 && <div className="table-scroll"><table className="mini manual-log">
      <thead><tr><th>Time (IST)</th><th>Who</th><th>Drug</th><th>What changed</th><th>Before</th><th>After</th><th>Note</th></tr></thead>
      <tbody>{rows.flatMap(e => {
        const day = fmtIST(e.at).split(',')[0];
        const head = day !== lastDay ? <tr key={`d${e.id}`} className="day-row"><td colSpan={7}>{day}</td></tr> : null;
        lastDay = day;
        const [b, a] = logValues(e);
        return [head, <tr key={e.id}>
          <td className="nowrap">{fmtIST(e.at).split(',').pop()}</td>
          <td className="nowrap">{e.editor}{e.source === 'database' && <div className="t-meta">in the Supabase database</div>}</td>
          <td><Link href={drugHref(e.drug_id)}>{names.get(e.drug_id) || e.drug_id}</Link></td>
          <td><strong>{ACTIONS[e.action] || e.action}</strong><div className="t-meta">{logField(e)}</div></td>
          <td className="val-before">{clip(b)}</td>
          <td className="val-after">{clip(a)}</td>
          <td>{e.note && !/^(hide|check):/.test(e.field) ? clip(e.note, 160) : '—'}</td>
        </tr>];
      })}</tbody>
    </table></div>}
    <Pager page={page} total={filtered.length} onChange={setPage} />
  </>;
}
