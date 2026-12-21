'use client';

import Link from 'next/link';
import { SignInControl } from './Editing';
import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import type { Trial } from '../lib/data';
import { ACTIONS_URL, PAGE_SIZE, cleanText, fmtIST, humanize, registrationsOf, statusTone } from '../lib/data';

/* ---------- Icons ---------- */
export const SearchIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
export const CloseIcon = () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M6 6l12 12M18 6 6 18" /></svg>;
export const DownloadIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 20h14" /></svg>;
export const ExternalIcon = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></svg>;
export const FilterIcon = () => <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 6h16M7 12h10M10 18h4" /></svg>;
export const BackIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>;

/* ---------- Layout ---------- */
type Page = 'trials' | 'drugs' | 'companies' | 'map' | 'calendar' | 'ask' | 'news' | 'changes' | 'agents' | 'health' | 'watchlist' | 'api';
const MAIN_NAV: Array<[Page, string, string]> = [
  ['trials', 'Trials', '/'], ['drugs', 'Drugs', '/drugs/'], ['companies', 'Companies', '/companies/'], ['news', 'News', '/news/'],
  ['calendar', 'Calendar', '/calendar/'], ['map', 'Map', '/map/'], ['ask', 'Ask', '/ask/'],
];
/** Pages about the data itself (how and when it was collected): kept out of the main row. */
const DATA_NAV: Array<[Page, string, string, string]> = [
  ['changes', 'Change history', '/changes/', 'What changed in the registries, day by day'],
  ['agents', 'Agents', '/agents/', 'The nightly collectors and what each one read'],
  ['health', 'Data health', '/health/', 'Checks on completeness and freshness'],
  ['api', 'API & MCP access', '/api-access/', 'Use the same data from your own tools'],
];

export function TopBar({ active, lastSync, loading, error }: { active: Page; lastSync?: string | null; loading: boolean; error: string }) {
  const dataActive = DATA_NAV.some(([k]) => k === active);
  return <header className="topbar">
    <div className="wrap topbar-row">
      <Link href="/" className="brand" aria-label="Fertility Trials Tracker: home">
        <BrandMark />
        <div><h1>Fertility Trials Tracker</h1><p>Drug &amp; biologic infertility trials · 2015 onward</p></div>
      </Link>
      <div className="sync-info">
        <span className={`dot ${loading ? 'busy' : error ? 'warn' : ''}`} />
        <span className="sync-text">{loading ? 'Loading data…' : error ? 'Data unavailable' : lastSync ? <>Updated {fmtIST(lastSync)} IST</> : 'Awaiting first sync'}</span>
        <span className="sync-actions"><SignInControl /></span>
      </div>
    </div>
    <div className="wrap">
      <nav className="mainnav" aria-label="Main">
        {MAIN_NAV.map(([k, label, href]) => <Link key={k} href={href} className={active === k ? 'on' : ''} aria-current={active === k ? 'page' : undefined}>{label}</Link>)}
        <MoreMenu active={active} on={dataActive} />
      </nav>
    </div>
  </header>;
}

function MoreMenu({ active, on }: { active: Page; on: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', close); document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);
  const current = DATA_NAV.find(([k]) => k === active);
  return <div className="navmore" ref={ref}>
    <button type="button" className={on ? 'on' : ''} aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen(o => !o)}>
      {current ? current[1] : 'Data & agents'} <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" style={{ transform: open ? 'rotate(180deg)' : undefined }}><path d="m6 9 6 6 6-6" /></svg>
    </button>
    {open && <div className="navmenu" role="menu">
      {DATA_NAV.map(([k, label, href, hint]) => <Link key={k} role="menuitem" href={href} className={active === k ? 'on' : ''} onClick={() => setOpen(false)}>
        <strong>{label}</strong><span>{hint}</span></Link>)}
      {ACTIONS_URL && <a role="menuitem" href={ACTIONS_URL} target="_blank" rel="noreferrer"><strong>Run log <ExternalIcon /></strong><span>Every nightly run on GitHub</span></a>}
    </div>}
  </div>;
}

/** The site's mark: a cell dividing (two overlapping circles) in a rounded square. */
export const BrandMark = () => <span className="brand-mark" aria-hidden="true">
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2"><circle cx="9.5" cy="12" r="5.5" /><circle cx="14.5" cy="12" r="5.5" opacity=".75" /></svg>
</span>;

export function StatusPill({ status }: { status: string }) {
  return <span className={`pill ${statusTone(status)}`}>{status === 'UNKNOWN' ? 'Unknown status' : humanize(status) || '—'}</span>;
}

/** A headline number. While the data loads ('–') it shows a placeholder bar instead of a dash. */
export function Metric({ label, value, sub }: { label: string; value: string; sub?: ReactNode }) {
  const waiting = value === '–';
  return <div className="metric"><div className="label">{label}</div>
    <div className="value">{waiting ? <span className="skel skel-num" aria-label="Loading" /> : value}</div>
    {sub && <div className="sub">{waiting ? <span className="skel skel-line" /> : sub}</div>}</div>;
}

/** Grey placeholder rows for a table that is still loading. */
export function SkeletonRows({ rows = 8, cols }: { rows?: number; cols: number }) {
  return <>{Array.from({ length: rows }, (_, i) => <tr key={i} className="static skel-row" aria-hidden="true">
    {Array.from({ length: cols }, (_, j) => <td key={j}><span className="skel" style={{ width: j === 0 ? `${70 - (i % 3) * 12}%` : `${50 + ((i + j) % 3) * 15}%` }} />{j === 0 && <span className="skel skel-sub" />}</td>)}
  </tr>)}</>;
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
