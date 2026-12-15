'use client';

import { useState } from 'react';
import type { ReactNode } from 'react';
import { fmtIST } from '../lib/data';
import Link from 'next/link';
import { REMOVED, checkOf, isRemoved, useEditing, valueText } from '../lib/editing';
import type { Edit, FollowKind, Item, ItemKind } from '../lib/editing';
import { CloseIcon } from './ui';

export function Modal({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return <>
    <div className="scrim" onClick={onClose} />
    <div className={`modal ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
      <div className="modal-head"><h3>{title}</h3><button className="icon-btn" onClick={onClose} aria-label="Close"><CloseIcon /></button></div>
      <div className="modal-body">{children}</div>
    </div>
  </>;
}

/** "Sign in" in the top bar (editors and clients who follow items); hidden when Supabase is not set up. */
export function SignInControl() {
  const ed = useEditing();
  const [open, setOpen] = useState(false);
  if (!ed.configured) return null;
  if (ed.email) return <span className="signin">
    <Link href="/watchlist/" className="watch-link">Watchlist{ed.follows.length ? ` (${ed.follows.length})` : ''}</Link>
    {' · '}{ed.email}{ed.isEditor && <span className="tag plain" style={{ marginLeft: 4 }}>Editor</span>}
    {' '}<button className="linklike" onClick={() => ed.signOut()}>Sign out</button>
  </span>;
  return <>
    <button className="btn" style={{ height: 30 }} onClick={() => setOpen(true)}>Sign in</button>
    {open && <SignInModal onClose={() => setOpen(false)} />}
  </>;
}

export function SignInModal({ onClose, reason }: { onClose: () => void; reason?: string }) {
  const ed = useEditing();
  const [mail, setMail] = useState('');
  const [pw, setPw] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  return <Modal title="Sign in" onClose={onClose}>
    <form onSubmit={async e => { e.preventDefault(); setBusy(true); const err = await ed.signIn(mail, pw); setBusy(false); if (err) setMsg(err); else { onClose(); setPw(''); } }}>
      {reason && <p style={{ marginTop: 0 }}>{reason}</p>}
      <label className="form-row"><span>Email</span><input className="field" type="email" autoComplete="username" value={mail} onChange={e => setMail(e.target.value)} required /></label>
      <label className="form-row"><span>Password</span><input className="field" type="password" autoComplete="current-password" value={pw} onChange={e => setPw(e.target.value)} required /></label>
      {msg && <div className="form-error">{msg}</div>}
      <div className="form-actions"><button className="btn primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></div>
      <p className="t-meta">Accounts are created by the site owner. Signed-in users can follow trials, drugs, companies and searches and get a weekly email; editors can also change drug profiles. Viewing the site needs no account.</p>
    </form>
  </Modal>;
}

/** Follow / Following toggle for a trial, drug, company or saved search. */
export function FollowButton({ kind, target, label, small }: { kind: FollowKind; target: string; label: string; small?: boolean }) {
  const ed = useEditing();
  const [signIn, setSignIn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  if (!ed.configured) return null;
  const f = ed.following(kind, target);
  async function toggle() {
    if (!ed.email) { setSignIn(true); return; }
    setBusy(true);
    const err = f ? await ed.unfollow(f.id) : await ed.follow(kind, target, label);
    setBusy(false); setMsg(err || '');
  }
  return <>
    <button className={`btn follow-btn ${f ? 'on' : ''}`} style={small ? { height: 28 } : undefined} disabled={busy} onClick={toggle}
      title={f ? 'You get this in your weekly digest. Click to stop following.' : 'Get changes and news about this in your weekly digest'}>
      {f ? '★ Following' : '☆ Follow'}</button>
    {msg && <span className="form-error" style={{ marginLeft: 6 }}>{msg}</span>}
    {signIn && <SignInModal onClose={() => setSignIn(false)} reason="Sign in to follow and get a weekly digest of changes and news." />}
  </>;
}

/** Edit one field; saving adds a new history row (old values are kept). */
export function EditFieldModal({ drugId, field, label, current, multiline, onClose }: { drugId: string; field: string; label: string; current: unknown; multiline?: boolean; onClose: () => void }) {
  const ed = useEditing();
  const [text, setText] = useState(valueText(current));
  const [note, setNote] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const isList = Array.isArray(current);
  async function save(value: unknown) {
    setBusy(true);
    const err = await ed.saveEdit(drugId, field, value, note);
    setBusy(false);
    if (err) setMsg(err); else onClose();
  }
  return <Modal title={`Edit ${label}`} onClose={onClose}>
    <label className="form-row"><span>{label}{isList && <em className="t-meta"> (separate items with commas)</em>}</span>
      {multiline || text.length > 80 ? <textarea className="field area" rows={5} value={text} onChange={e => setText(e.target.value)} /> : <input className="field" value={text} onChange={e => setText(e.target.value)} />}
    </label>
    <label className="form-row"><span>Source or note <em className="t-meta">(optional, shown in history)</em></span><input className="field" value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. EMA EPAR, company press release, URL" /></label>
    {msg && <div className="form-error">{msg}</div>}
    <div className="form-actions">
      <button className="btn ghost danger" disabled={busy} onClick={() => { if (window.confirm(`Remove ${label} from this profile? The researched value is kept in the history and "Reset to default" brings it back.`)) save(REMOVED); }} title="Delete this value from the profile">Remove value</button>
      <button className="btn ghost" disabled={busy} onClick={() => save(null)} title="Undo edits and show the researched or automatic value again">Reset to default</button>
      <button className="btn primary" disabled={busy} onClick={() => save(isList ? text.split(',').map(s => s.trim()).filter(Boolean) : text.trim())}>{busy ? 'Saving…' : 'Save'}</button>
    </div>
  </Modal>;
}

function historyLabel(field: string, labels: Record<string, string>): string {
  if (field.startsWith('check:')) return `Cross-check · ${labels[field.slice(6)] || field.slice(6)}`;
  if (field.startsWith('hide:')) return `Hide · ${labels[field.slice(5)] || field.slice(5)}`;
  return labels[field] || field;
}

function historyValue(e: Edit): ReactNode {
  if (e.value === null) return <em className="t-meta">{e.field.startsWith('check:') ? 'mark cleared' : 'reset to default'}</em>;
  if (isRemoved(e.value)) return <em className="t-meta">removed</em>;
  if (e.field.startsWith('hide:')) return e.value === true ? 'hidden' : 'restored';
  if (e.field.startsWith('check:')) { const st = (e.value as { status?: string }).status; return st === 'verified' ? '✓ verified' : st === 'needs_fix' ? 'needs correction' : valueText(e.value); }
  return valueText(e.value).slice(0, 300);
}

export function HistoryList({ edits, labels }: { edits: Edit[]; labels: Record<string, string> }) {
  if (!edits.length) return <div className="note">No edits yet. Values come from research files and automatic sources.</div>;
  return <table className="mini">
    <thead><tr><th>When (IST)</th><th>Field</th><th>New value</th><th>Editor</th><th>Note</th></tr></thead>
    <tbody>{edits.map(e => <tr key={e.id}>
      <td className="nowrap">{fmtIST(e.created_at)}</td>
      <td>{historyLabel(e.field, labels)}</td>
      <td>{historyValue(e)}</td>
      <td className="nowrap">{e.editor}</td>
      <td>{e.note || '—'}</td>
    </tr>)}</tbody>
  </table>;
}

const MILESTONE_TYPES = ['Regulatory', 'Readout', 'Launch', 'Patent', 'Milestone', 'Inflection point'];

const ADD_FORMS: Record<ItemKind, { title: string; required: string[]; fields: Array<[string, string]>; initial: Record<string, string> }> = {
  milestone: { title: 'Add milestone', required: ['label', 'title'], initial: { type: 'Regulatory', status: 'past' },
    fields: [['label', 'When (as shown, e.g. "Q4 2026", "12 Mar 2027")'], ['date', 'Sort date (YYYY-MM-DD, approximate is fine)'], ['region', 'Region (e.g. US, EU)'], ['title', 'What happens'], ['detail', 'Detail (optional)'], ['source_label', 'Source name'], ['source_url', 'Source link']] },
  result: { title: 'Add result', required: ['trial', 'endpoint', 'result'], initial: { kind: 'efficacy' },
    fields: [['trial', 'Trial name'], ['phase', 'Phase · year'], ['population', 'Population'], ['duration', 'Duration'], ['dose', 'Dose'], ['endpoint', 'Endpoint'], ['result', 'Result'], ['comparator', 'Comparator'], ['source_label', 'Source name'], ['source_url', 'Source link']] },
  trial: { title: 'Add a trial to this drug', required: ['id'], initial: {},
    fields: [['id', 'Trial ID (NCT number, EudraCT or CTIS number)'], ['reason', 'Why it belongs here (optional)']] },
  news: { title: 'Add news', required: ['title', 'url'], initial: {},
    fields: [['title', 'Headline'], ['url', 'Link'], ['date', 'Date (YYYY-MM-DD)'], ['company', 'Company or source'], ['summary', 'One-line summary (optional)']] },
  upcoming: { title: 'Add upcoming event', required: ['when', 'text'], initial: {},
    fields: [['when', 'When (as shown, e.g. "Q2 2027")'], ['date', 'Sort date (YYYY-MM-DD, approximate is fine)'], ['text', 'What is expected'], ['source_label', 'Source name'], ['source_url', 'Source link']] },
};

/** Add a milestone, result, trial, news item or upcoming event. `check` returns an error text or null. */
export function AddItemModal({ drugId, kind, onClose, check }: { drugId: string; kind: ItemKind; onClose: () => void; check?: (d: Record<string, string>) => string | null }) {
  const ed = useEditing();
  const form = ADD_FORMS[kind];
  const [d, setD] = useState<Record<string, string>>(form.initial);
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: { target: { value: string } }) => setD(prev => ({ ...prev, [k]: e.target.value }));
  async function save() {
    if (form.required.some(k => !d[k]?.trim())) { setMsg(`Please fill: ${form.required.join(', ')}`); return; }
    const problem = check?.(d);
    if (problem) { setMsg(problem); return; }
    const { source_label, source_url, ...rest } = d;
    const data: Record<string, unknown> = { ...rest };
    if (kind === 'milestone' || kind === 'result' || kind === 'upcoming') data.source = source_label || source_url ? { label: source_label || source_url, url: source_url || '' } : null;
    if (kind === 'trial') data.id = d.id.trim().toUpperCase();
    setBusy(true);
    const err = await ed.saveItem(drugId, kind, data);
    setBusy(false);
    if (err) setMsg(err); else onClose();
  }
  return <Modal title={form.title} onClose={onClose} wide={kind === 'milestone' || kind === 'result'}>
    <div className={kind === 'milestone' || kind === 'result' ? 'form-grid' : ''}>
      {kind === 'milestone' && <>
        <label className="form-row"><span>Type</span><select className="field" value={d.type} onChange={set('type')}>{MILESTONE_TYPES.map(t => <option key={t}>{t}</option>)}</select></label>
        <label className="form-row"><span>Status</span><select className="field" value={d.status} onChange={set('status')}><option value="past">Happened</option><option value="expected">Expected</option></select></label>
      </>}
      {kind === 'result' && <label className="form-row"><span>Kind</span><select className="field" value={d.kind} onChange={set('kind')}><option value="efficacy">Efficacy</option><option value="safety">Safety</option></select></label>}
      {form.fields.map(([k, label]) => <label className="form-row" key={k}><span>{label}</span><input className="field" value={d[k] || ''} onChange={set(k)} /></label>)}
    </div>
    {msg && <div className="form-error">{msg}</div>}
    <div className="form-actions"><button className="btn primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save'}</button></div>
  </Modal>;
}

/** Cross-validation mark on a field or section: shows who verified it, or what needs fixing. */
export function VerifyControl({ drugId, checkKey, label, edits, canEdit }: { drugId: string; checkKey: string; label: string; edits: Edit[]; canEdit: boolean }) {
  const ed = useEditing();
  const c = checkOf(edits, checkKey);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  if (!c && !canEdit) return null;
  const when = c ? fmtIST(c.at).split(',')[0] : '';
  async function mark(status: 'verified' | 'needs_fix' | null) {
    setBusy(true);
    await ed.saveEdit(drugId, `check:${checkKey}`, status ? { status, note: note.trim() } : null, note.trim() || undefined);
    setBusy(false); setOpen(false); setNote('');
  }
  return <>
    {c ? <button className={`vbadge ${c.status === 'verified' ? 'ok' : 'fix'}`} disabled={!canEdit} onClick={() => setOpen(true)}
      title={`${c.status === 'verified' ? 'Verified' : 'Needs correction'} by ${c.editor} on ${when}${c.note ? ` · ${c.note}` : ''}`}>
      {c.status === 'verified' ? '✓ Verified' : '! Needs fix'}</button>
      : <button className="vbadge none" onClick={() => setOpen(true)} title={`Cross-check ${label}`}>Verify</button>}
    {open && <Modal title={`Cross-check · ${label}`} onClose={() => setOpen(false)}>
      {c && <p className="t-meta" style={{ marginTop: 0 }}>{c.status === 'verified' ? 'Verified' : 'Marked as needing a fix'} by {c.editor} on {when}{c.note ? ` · ${c.note}` : ''}</p>}
      <label className="form-row"><span>Note or source checked <em className="t-meta">(optional, kept in history)</em></span>
        <input className="field" value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. Checked against EMA EPAR, 14 Dec 2026" /></label>
      <div className="form-actions">
        {c && <button className="btn ghost" disabled={busy} onClick={() => mark(null)}>Clear mark</button>}
        <button className="btn" disabled={busy} onClick={() => mark('needs_fix')}>Needs correction</button>
        <button className="btn primary" disabled={busy} onClick={() => mark('verified')}>Mark verified</button>
      </div>
    </Modal>}
  </>;
}

/** Everything hidden or removed on a profile, with Restore. */
export function HiddenEntries({ drugId, edits, items, labelOf, onClose }: {
  drugId: string; edits: Edit[]; items: Item[]; labelOf: (key: string) => string; onClose: () => void;
}) {
  const ed = useEditing();
  const latest = new Map<string, Edit>();
  for (const e of edits) if (!latest.has(e.field)) latest.set(e.field, e); // edits come newest first
  const rows = [...latest.values()].filter(e => (e.field.startsWith('hide:') && e.value === true) || isRemoved(e.value));
  return <Modal title="Hidden and removed entries" onClose={onClose} wide>
    {!rows.length && !items.length && <div className="note">Nothing is hidden on this profile.</div>}
    {(rows.length > 0 || items.length > 0) && <table className="table"><thead><tr><th>Entry</th><th>By</th><th>When</th><th /></tr></thead><tbody>
      {rows.map(e => <tr key={e.id} className="static">
        <td>{e.field.startsWith('hide:') ? labelOf(e.field.slice(5)) : `Field: ${labelOf(e.field)}`}{e.note && <div className="t-meta">{e.note}</div>}</td>
        <td className="t-meta">{e.editor}</td><td className="t-meta nowrap">{fmtIST(e.created_at)}</td>
        <td><button className="linklike" onClick={() => ed.saveEdit(drugId, e.field, e.field.startsWith('hide:') ? false : null, 'Restored')}>Restore</button></td>
      </tr>)}
      {items.map(i => <tr key={`i${i.id}`} className="static">
        <td>Added {i.kind}: {String(i.data.title || i.data.trial || i.data.text || i.data.id || i.data.label || '')}</td>
        <td className="t-meta">{i.editor}</td><td className="t-meta nowrap">{fmtIST(i.created_at)}</td>
        <td><button className="linklike" onClick={() => ed.setItemHidden(i.id, false)}>Restore</button></td>
      </tr>)}
    </tbody></table>}
    <p className="t-meta">Hidden entries stay in the edit history. Restoring shows them on the profile again.</p>
  </Modal>;
}
