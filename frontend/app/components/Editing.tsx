'use client';

import { useState } from 'react';
import type { ReactNode } from 'react';
import { fmtIST } from '../lib/data';
import { useEditing, valueText } from '../lib/editing';
import type { Edit } from '../lib/editing';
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

/** "Editor sign-in" in the top bar; hidden when editing is not set up. */
export function SignInControl() {
  const ed = useEditing();
  const [open, setOpen] = useState(false);
  const [mail, setMail] = useState('');
  const [pw, setPw] = useState('');
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  if (!ed.configured) return null;
  if (ed.email) return <span className="signin">{ed.email} <button className="linklike" onClick={() => ed.signOut()}>Sign out</button></span>;
  return <>
    <button className="btn" style={{ height: 30 }} onClick={() => setOpen(true)}>Editor sign-in</button>
    {open && <Modal title="Editor sign-in" onClose={() => setOpen(false)}>
      <form onSubmit={async e => { e.preventDefault(); setBusy(true); const err = await ed.signIn(mail, pw); setBusy(false); if (err) setMsg(err); else { setOpen(false); setPw(''); } }}>
        <label className="form-row"><span>Email</span><input className="field" type="email" autoComplete="username" value={mail} onChange={e => setMail(e.target.value)} required /></label>
        <label className="form-row"><span>Password</span><input className="field" type="password" autoComplete="current-password" value={pw} onChange={e => setPw(e.target.value)} required /></label>
        {msg && <div className="form-error">{msg}</div>}
        <div className="form-actions"><button className="btn primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></div>
        <p className="t-meta">Editor accounts are created by the site owner in Supabase. Viewing the site needs no account.</p>
      </form>
    </Modal>}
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
      <button className="btn ghost" disabled={busy} onClick={() => save(null)} title="Remove the edit and show the researched or automatic value again">Reset to default</button>
      <button className="btn primary" disabled={busy} onClick={() => save(isList ? text.split(',').map(s => s.trim()).filter(Boolean) : text.trim())}>{busy ? 'Saving…' : 'Save'}</button>
    </div>
  </Modal>;
}

export function HistoryList({ edits, labels }: { edits: Edit[]; labels: Record<string, string> }) {
  if (!edits.length) return <div className="note">No edits yet. Values come from research files and automatic sources.</div>;
  return <table className="mini">
    <thead><tr><th>When (IST)</th><th>Field</th><th>New value</th><th>Editor</th><th>Note</th></tr></thead>
    <tbody>{edits.map(e => <tr key={e.id}>
      <td className="nowrap">{fmtIST(e.created_at)}</td>
      <td>{labels[e.field] || e.field}</td>
      <td>{e.value === null ? <em className="t-meta">reset to default</em> : valueText(e.value).slice(0, 300)}</td>
      <td className="nowrap">{e.editor}</td>
      <td>{e.note || '—'}</td>
    </tr>)}</tbody>
  </table>;
}

const MILESTONE_TYPES = ['Regulatory', 'Readout', 'Launch', 'Patent', 'Milestone', 'Inflection point'];

/** Add a milestone or an efficacy/safety result. */
export function AddItemModal({ drugId, kind, onClose }: { drugId: string; kind: 'milestone' | 'result'; onClose: () => void }) {
  const ed = useEditing();
  const [d, setD] = useState<Record<string, string>>(kind === 'milestone' ? { type: 'Regulatory', status: 'past' } : { kind: 'efficacy' });
  const [msg, setMsg] = useState('');
  const set = (k: string) => (e: { target: { value: string } }) => setD(prev => ({ ...prev, [k]: e.target.value }));
  const fields: Array<[string, string, string?]> = kind === 'milestone'
    ? [['label', 'When (as shown, e.g. "Q4 2026", "12 Mar 2027")'], ['date', 'Sort date (YYYY-MM-DD, approximate is fine)'], ['region', 'Region (e.g. US, EU)'], ['title', 'What happens'], ['detail', 'Detail (optional)'], ['source_label', 'Source name'], ['source_url', 'Source link']]
    : [['trial', 'Trial name'], ['phase', 'Phase · year'], ['population', 'Population'], ['duration', 'Duration'], ['dose', 'Dose'], ['endpoint', 'Endpoint'], ['result', 'Result'], ['comparator', 'Comparator'], ['source_label', 'Source name'], ['source_url', 'Source link']];
  async function save() {
    const required = kind === 'milestone' ? ['label', 'title'] : ['trial', 'endpoint', 'result'];
    if (required.some(k => !d[k]?.trim())) { setMsg(`Please fill: ${required.join(', ')}`); return; }
    const { source_label, source_url, ...rest } = d;
    const err = await ed.saveItem(drugId, kind, { ...rest, source: source_label || source_url ? { label: source_label || source_url, url: source_url || '' } : null });
    if (err) setMsg(err); else onClose();
  }
  return <Modal title={kind === 'milestone' ? 'Add milestone' : 'Add result'} onClose={onClose} wide>
    <div className="form-grid">
      {kind === 'milestone' ? <>
        <label className="form-row"><span>Type</span><select className="field" value={d.type} onChange={set('type')}>{MILESTONE_TYPES.map(t => <option key={t}>{t}</option>)}</select></label>
        <label className="form-row"><span>Status</span><select className="field" value={d.status} onChange={set('status')}><option value="past">Happened</option><option value="expected">Expected</option></select></label>
      </> : <label className="form-row"><span>Kind</span><select className="field" value={d.kind} onChange={set('kind')}><option value="efficacy">Efficacy</option><option value="safety">Safety</option></select></label>}
      {fields.map(([k, label]) => <label className="form-row" key={k}><span>{label}</span><input className="field" value={d[k] || ''} onChange={set(k)} /></label>)}
    </div>
    {msg && <div className="form-error">{msg}</div>}
    <div className="form-actions"><button className="btn primary" onClick={save}>Save</button></div>
  </Modal>;
}
