'use client';

import Link from 'next/link';
import { SignInControl } from './Editing';
import type { ReactNode } from 'react';
import type { Trial } from '../lib/data';
import { ACTIONS_URL, PAGE_SIZE, cleanText, fmtIST, humanize, registrationsOf, statusTone } from '../lib/data';

/* ---------- Icons ---------- */
export const SearchIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
export const CloseIcon = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M6 6l12 12M18 6 6 18" /></svg>;
export const DownloadIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 20h14" /></svg>;
export const ExternalIcon = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></svg>;
export const BackIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>;

/* ---------- Layout ---------- */
export function TopBar({ active, lastSync, loading, error }: { active: 'trials' | 'drugs' | 'companies' | 'map' | 'calendar' | 'ask' | 'news' | 'changes' | 'agents' | 'health' | 'watchlist'; lastSync?: string | null; loading: boolean; error: string }) {
  return <header className="topbar">
    <div className="wrap">
      <div className="brand">
        <div className="brand-mark">F</div>
        <div><h1>Fertility Trials Tracker</h1><p>Drug &amp; biologic infertility trials · 2015 onward</p></div>
      </div>
      <nav className="mainnav">
        <Link href="/" className={active === 'trials' ? 'on' : ''}>Trials</Link>
        <Link href="/drugs/" className={active === 'drugs' ? 'on' : ''}>Drug profiles</Link>
        <Link href="/companies/" className={active === 'companies' ? 'on' : ''}>Companies</Link>
        <Link href="/map/" className={active === 'map' ? 'on' : ''}>Map</Link>
        <Link href="/calendar/" className={active === 'calendar' ? 'on' : ''}>Calendar</Link>
        <Link href="/news/" className={active === 'news' ? 'on' : ''}>News</Link>
        <Link href="/ask/" className={active === 'ask' ? 'on' : ''}>Ask</Link>
        <Link href="/changes/" className={active === 'changes' ? 'on' : ''}>Change history</Link>
        <Link href="/agents/" className={active === 'agents' ? 'on' : ''}>Agents</Link>
        <Link href="/health/" className={active === 'health' ? 'on' : ''}>Data health</Link>
      </nav>
      <div className="sync-info">
        <span className={`dot ${error ? 'warn' : ''}`} />
        {loading ? 'Loading…' : error ? 'Data unavailable' : lastSync ? <>Updated {fmtIST(lastSync)} IST</> : 'Awaiting first sync'}
        {ACTIONS_URL && <a href={ACTIONS_URL} target="_blank" rel="noreferrer" style={{ marginLeft: 6 }}>Run log</a>}
        <span style={{ marginLeft: 8 }}><SignInControl /></span>
      </div>
    </div>
  </header>;
}

export function StatusPill({ status }: { status: string }) {
  return <span className={`pill ${statusTone(status)}`}>{status === 'UNKNOWN' ? 'Unknown status' : humanize(status) || '—'}</span>;
}

export function Metric({ label, value, sub }: { label: string; value: string; sub?: ReactNode }) {
  return <div className="metric"><div className="label">{label}</div><div className="value">{value}</div>{sub && <div className="sub">{sub}</div>}</div>;
}

export function Pager({ page, total, onChange }: { page: number; total: number; onChange: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (total <= PAGE_SIZE) return null;
  return <div className="pager">
    <span>{page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total.toLocaleString('en-IN')}</span>
    <div className="btns">
      <button className="btn" disabled={!page} onClick={() => onChange(page - 1)}>Previous</button>
      <span style={{ padding: '0 6px' }}>Page {page + 1} of {pages}</span>
      <button className="btn" disabled={page + 1 >= pages} onClick={() => onChange(page + 1)}>Next</button>
    </div>
  </div>;
}

export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return <section className="section"><div className="section-head"><h3>{title}</h3>{aside}</div>{children}</section>;
}

export function Facts({ items }: { items: Array<[string, ReactNode]> }) {
  const shown = items.filter(([, v]) => v !== '' && v !== null && v !== undefined && v !== '—');
  if (!shown.length) return null;
  return <div className="facts">{shown.map(([k, v]) => <div className="fact" key={k}><div className="k">{k}</div><div className="v">{v}</div></div>)}</div>;
}

export function Criteria({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: string[] = [];
  const flush = () => { if (list.length) { blocks.push(<ul key={`ul${blocks.length}`}>{list.map((li, i) => <li key={i}>{li}</li>)}</ul>); list = []; } };
  cleanText(text).split('\n').map(l => l.trim()).filter(Boolean).forEach(line => {
    const bullet = /^([*\-•]|\d+[.)])\s+/.exec(line);
    if (bullet) list.push(line.slice(bullet[0].length));
    else if (/:$/.test(line) && line.length < 80) { flush(); blocks.push(<h4 key={`h${blocks.length}`}>{line.replace(/:$/, '')}</h4>); }
    else { flush(); blocks.push(<p key={`p${blocks.length}`}>{line}</p>); }
  });
  flush();
  return <div className="criteria">{blocks}</div>;
}

/* ---------- Charts (single series, one hue) ---------- */
export type BarDatum = { label: string; value: number; href?: string; onClick?: () => void };

/** Ranked horizontal bars with the value at the tip. */
export function BarList({ data, total, max = 8, unit = 'trials' }: { data: BarDatum[]; total?: number; max?: number; unit?: string }) {
  const rows = data.slice(0, max);
  const top = Math.max(1, ...rows.map(d => d.value));
  if (!rows.length) return <div className="note">No data.</div>;
  return <div className="barlist" role="table">
    {rows.map(d => {
      const share = total ? ` · ${Math.round((d.value / total) * 100)}% of trials` : '';
      const label = d.href ? <Link href={d.href}>{d.label}</Link> : d.onClick ? <button className="linklike" onClick={d.onClick}>{d.label}</button> : d.label;
      return <div className="bar-row" role="row" key={d.label} title={`${d.label}: ${d.value} ${unit}${share}`}>
        <div className="bar-label" role="cell">{label}</div>
        <div className="bar-track" role="cell"><div className="bar-fill" style={{ width: `${(d.value / top) * 100}%` }} /><span className="bar-value">{d.value}</span></div>
      </div>;
    })}
    {data.length > max && <div className="t-meta" style={{ marginTop: 6 }}>+ {data.length - max} more</div>}
  </div>;
}

/** Vertical columns for counts over consecutive years. */
export function YearColumns({ counts, from, to }: { counts: Map<number, number>; from: number; to: number }) {
  const years: number[] = [];
  for (let y = from; y <= to; y++) years.push(y);
  const top = Math.max(1, ...years.map(y => counts.get(y) || 0));
  const peak = years.reduce((best, y) => ((counts.get(y) || 0) > (counts.get(best) || 0) ? y : best), years[0]);
  return <div className="cols" role="table" aria-label="Trials first posted per year">
    <div className="cols-plot">
      {years.map(y => {
        const v = counts.get(y) || 0;
        return <div className="col" role="row" key={y} title={`${y}: ${v} trial${v === 1 ? '' : 's'} first posted`}>
          <div className="col-bar-wrap">
            {(y === peak || y === to) && v > 0 && <span className="col-value">{v}</span>}
            <div className="col-bar" style={{ height: `${(v / top) * 100}%`, minHeight: v ? 3 : 0 }} />
          </div>
          <div className="col-label" role="cell">{String(y).slice(2)}</div>
        </div>;
      })}
    </div>
    <div className="t-meta" style={{ marginTop: 6 }}>Year first posted ({from}–{to}). Hover a column for the count.</div>
  </div>;
}

/** Every registry ID of a trial, e.g. "CT.gov NCT04983173 · CTIS 2024-514322-23-00 · EudraCT 2021-000941-42". */
export function RegistryIds({ trial, compact = false }: { trial: Trial; compact?: boolean }) {
  const regs = registrationsOf(trial);
  const short = (r: string) => (r === 'ClinicalTrials.gov' ? 'NCT' : r);
  return <span className="reg-ids">{regs.map(r => <span key={r.registry + r.id} className={`reg-id ${r.in_dataset ? '' : 'ext'}`} title={`${r.registry}: ${r.id}${r.in_dataset ? '' : ' (registration listed by the trial; not in the tracked dataset)'}`}>
    {!compact || regs.length > 1 ? <span className="reg-name">{short(r.registry)}</span> : null}<span className="mono">{r.id}</span>
  </span>)}</span>;
}
