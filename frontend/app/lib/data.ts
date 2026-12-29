'use client';

import { useEffect, useRef, useState } from 'react';

export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH || '';
export const ACTIONS_URL = process.env.NEXT_PUBLIC_GITHUB_ACTIONS_URL || '';
export const PAGE_SIZE = 25;

/* ---------- Types ---------- */
export type Obj = Record<string, unknown>;
export type Trial = {
  registry: string; registry_id: string; title: string; status: string;
  sponsor: string; sponsor_type: string; conditions: string[]; company_id?: string;
  /** Indications named in the inclusion criteria beyond the registry's conditions, with the criterion that names each. */
  inclusion_indications?: Array<{ term: string; quote: string }>;
  interventions: Array<Obj>; phase: string[]; study_type: string;
  start_date?: string | null; completion_date?: string | null;
  first_posted?: string | null; last_updated?: string | null;
  country_names: string[]; source_url: string; retrieved_at?: string; raw: Obj;
  drug_ids?: string[]; intervention_drug_ids?: string[][];
  /** STATUS RULE: the registry still says Not yet recruiting, the sponsor's news says the first patient was dosed/enrolled. */
  status_registry?: string; status_source?: { date: string | null; url: string; title: string; company: string; sentence: string; rule: string };
  // Cross-registry linking (same trial on ClinicalTrials.gov / CTIS / EudraCT)
  group_id?: string; is_primary?: boolean; registrations?: Registration[];
  link_reasons?: Array<{ method: 'id' | 'ctis' | 'title'; records: string[]; detail: string }>;
};
export type Registration = { registry: string; id: string; url: string; status: string | null; in_dataset: boolean };
export type HistoryItem = {
  id: number; registry: string; registry_id: string; title: string; sponsor: string;
  change_type: string; changed_fields: string[];
  /** Readable list of changed fields (published history). Older files carried full snapshots instead. */
  diff?: FieldChange[] | null; previous?: Obj | null; current?: Obj;
  detected_at: string; source_last_updated?: string | null;
  /** One-line description written by the nightly job. */ summary?: string;
};
export type FieldChange = {
  label: string; before: string; after: string;
  /** 'Key details' or 'Registry record' */ section?: string;
  /** value: short before → after · list: items added/removed · text: long text, shown as a word diff */ kind?: 'value' | 'list' | 'text';
  added?: string[]; removed?: string[];
};
export type Metadata = {
  trial_count: number; unique_trial_count?: number; linked_trial_count?: number; history_count: number; drug_count?: number; update_count?: number; added_count?: number;
  last_sync: { completed_at?: string | null; found?: number; saved?: number; error?: string | null } | null;
};
export type FdaLabel = {
  generic_name: string; brand_names: string[]; manufacturers: string[];
  pharm_class_epc: string[]; pharm_class_moa: string[]; route: string[];
  rxcui: string | null; unii: string | null; set_id: string | null;
  indications: string; mechanism: string; boxed_warning: string;
};
export type Drug = {
  id: string; name: string; cls: string; about: string; generic: boolean; uncatalogued: boolean;
  names_seen: string[]; trial_ids: string[]; fda: FdaLabel | null;
  /** Automatic profile fields (FDA label, Drugs@FDA, ChEMBL, trials), each with its source. */
  auto?: Record<string, { value: unknown; source: string }> & { _links?: { chembl?: string } };
  /** Researched facts from backend/data/drug_research.json. */
  research?: DrugResearch | null;
  /** US (Drugs@FDA) and EU (EMA) approvals. */
  approvals?: Approvals;
};
export type UsApproval = { date: string; application: string; holder: string; brands: string[]; url: string };
export type EuApproval = { name: string; holder: string; status: string; date: string | null; ended: string | null; url: string; substance: string; indication: string; generic: boolean; biosimilar: boolean; orphan: boolean };
export type UsPatent = { patent: string; expires: string | null; trade_name: string; holder: string; application: string; covers: string[]; use_code: string; use_meaning?: string; url: string };
export type UsExclusivity = { code: string; meaning: string; expires: string | null; trade_name: string };
/** A US product listed in the FDA Orange Book (openFDA Orange Book API). */
export type UsProduct = { brand: string; holder: string; application: string; product_no?: string; ingredients: string; dosage_form: string; route: string; status: string; reference_listed_drug: boolean; te_codes: string[]; approved: string | null; url: string };
export type Approvals = { us: UsApproval | null; eu: EuApproval[]; us_patents?: UsPatent[]; us_exclusivity?: UsExclusivity[]; us_products?: UsProduct[]; us_products_total?: number; us_generics?: number };
export type SourceRef = { label: string; url: string };
export type Milestone = { date: string; label: string; type: string; region: string; title: string; detail?: string; status?: string; source?: SourceRef | null };
export type ResultRow = { kind: 'efficacy' | 'safety'; trial: string; phase?: string; population?: string; duration?: string; dose?: string; endpoint: string; result: string; comparator?: string; source?: SourceRef | null };
export type DrugResearch = { fields: Record<string, string>; sources: Record<string, SourceRef[]>; milestones: Milestone[]; results: ResultRow[] };

/* ---------- Data loading ---------- */
const cache = new Map<string, Promise<unknown>>();
export function loadJson<T>(name: string): Promise<T> {
  if (!cache.has(name)) {
    cache.set(name, fetch(`${BASE_PATH}/data/${name}.json`).then(r => {
      if (!r.ok) throw new Error('The dataset has not been published yet.');
      return r.json();
    }));
  }
  return cache.get(name) as Promise<T>;
}

export function useDataset() {
  const [trials, setTrials] = useState<Trial[]>([]);
  const [drugs, setDrugs] = useState<Drug[]>([]);
  const [metadata, setMetadata] = useState<Metadata | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  useEffect(() => {
    // trials_lite.json holds every trial without most of its registry record (about a sixth of the size);
    // trials.json is the fallback until the first export that writes it.
    Promise.all([loadJson<Trial[]>('trials_lite').catch(() => loadJson<Trial[]>('trials')), loadJson<Drug[]>('drugs').catch(() => []), loadJson<Metadata>('metadata')])
      .then(([t, d, m]) => { setTrials(t); setDrugs(d as Drug[]); setMetadata(m); })
      .catch(e => setError(e instanceof Error ? e.message : 'Could not load data.'))
      .finally(() => setLoading(false));
  }, []);
  return { trials, drugs, metadata, loading, error };
}

/** Which trial_raw/NN.json file holds a trial's full registry record (FNV-1a, as backend/app/site_files.py). */
export function rawShardOf(registryId: string): string {
  let h = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(registryId)) { h ^= byte; h = Math.imul(h, 0x01000193) >>> 0; }
  return String(h % 64).padStart(2, '0');
}

/** The trial with its full registry record, for the trial page (the list pages load a shortened one). */
export function useFullTrial(trial: Trial | null): { full: Trial | null; loading: boolean } {
  const [raw, setRaw] = useState<{ id: string; raw: Obj | null } | null>(null);
  const id = trial?.registry_id || '';
  useEffect(() => {
    if (!id) return;
    let live = true;
    loadJson<Record<string, Obj>>(`trial_raw/${rawShardOf(id)}`)
      .then(shard => { if (live) setRaw({ id, raw: shard[id] || null }); })
      .catch(() => { if (live) setRaw({ id, raw: null }); });  // not published yet: the shortened record is shown
    return () => { live = false; };
  }, [id]);
  if (!trial) return { full: null, loading: false };
  if (!raw || raw.id !== id) return { full: trial, loading: true };
  return { full: raw.raw ? { ...trial, raw: raw.raw } : trial, loading: false };
}

/** Update history is large, so it loads only when a view needs it. */
export function useHistory(enabled: boolean) {
  const [history, setHistory] = useState<HistoryItem[] | null>(null);
  useEffect(() => {
    if (!enabled || history) return;
    loadJson<HistoryItem[]>('history').then(setHistory).catch(() => setHistory([]));
  }, [enabled, history]);
  return history;
}

/* ---------- Small helpers ---------- */
export const obj = (v: unknown): Obj => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : {});
export const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
export const str = (v: unknown): string => (v === null || v === undefined ? '' : String(v));
export const path = (o: unknown, p: string): unknown => p.split('.').reduce<unknown>((acc, key) => obj(acc)[key], o);

const SMALL_WORDS = new Set(['of', 'by', 'and', 'or', 'not', 'for', 'to', 'in']);
export function humanize(value: string): string {
  if (!value) return '';
  const words = value.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').trim().toLowerCase().split(/\s+/);
  return words.map((w, i) => (i > 0 && SMALL_WORDS.has(w) ? w : i === 0 ? w[0].toUpperCase() + w.slice(1) : w)).join(' ');
}
export function phaseLabel(phases?: string[]): string {
  const list = (phases || []).filter(Boolean);
  if (!list.length) return '—';
  if (list.every(p => p === 'NA')) return 'N/A';
  return list.map(p => {
    if (/^phase\s/i.test(p)) return p;
    if (p === 'EARLY_PHASE1') return 'Phase Early 1';
    return 'Phase ' + p.replace('PHASE', '');
  }).join('/');
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fmtDate(value?: string | null): string {
  if (!value) return '—';
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(value);
  if (!m) return value;
  const month = MONTHS[Number(m[2]) - 1] || m[2];
  return m[3] ? `${Number(m[3])} ${month} ${m[1]}` : `${month} ${m[1]}`;
}
export function fmtIST(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }).format(d);
}
export function sponsorTypeLabel(type: string): string {
  const t = (type || '').toUpperCase();
  if (t === 'INDUSTRY') return 'Industry';
  if (t === 'OTHER_GOV' || t === 'FED' || t === 'NIH') return 'Government';
  if (t === 'NETWORK') return 'Network';
  if (t === 'INDIV') return 'Individual';
  if (t === 'OTHER') return 'Academic / other';
  return 'Unknown';
}
export function sponsorGroup(type: string): 'industry' | 'academic' | 'government' {
  const label = sponsorTypeLabel(type);
  return label === 'Industry' ? 'industry' : label === 'Government' ? 'government' : 'academic';
}
export const ACTIVE_STATUSES = ['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION', 'ACTIVE_NOT_RECRUITING', 'ONGOING'];
export function statusTone(status: string): string {
  switch (status) {
    case 'RECRUITING': case 'ENROLLING_BY_INVITATION': return 'green';
    case 'NOT_YET_RECRUITING': return 'blue';
    case 'ACTIVE_NOT_RECRUITING': case 'ONGOING': return 'violet';
    case 'TERMINATED': case 'WITHDRAWN': case 'SUSPENDED': case 'NOT_AUTHORISED': return 'red';
    case 'UNKNOWN': return 'amber';
    default: return '';
  }
}
export function cleanText(text: string): string {
  return text.replace(/\\([<>=*_\[\]()~^#+-])/g, '$1').replace(/\r/g, '');
}
/** Registry IDs: NCT01234567 (ClinicalTrials.gov), 2021-000941-42 (EudraCT), 2025-524327-53-00 (CTIS). */
export const TRIAL_ID_RE = /^(NCT\d{8}|\d{4}-\d{6}-\d{2}(-\d{2})?|ISRCTN\d{8}|ACTRN\d{14}|IRCT\d{8,}N\d+|ChiCTR[-A-Z]*\d{6,}|CTRI\/\d{4}\/\d{2,3}\/\d{6}|jRCT[a-z]?\d{9,10})$/;
/** Registries other than the US and EU ones (Phase 2). */
export const NATIONAL_REGISTRIES = ['ISRCTN', 'ANZCTR', 'IRCT', 'ChiCTR', 'CTRI', 'jRCT'];
export function registryShort(registry: string): string {
  return registry === 'ClinicalTrials.gov' ? 'CT.gov' : registry;
}
/** All registrations of a trial (its own ID when the data predates linking). */
export function registrationsOf(t: Trial): Registration[] {
  return t.registrations?.length ? t.registrations : [{ registry: t.registry, id: t.registry_id, url: t.source_url, status: t.status, in_dataset: true }];
}
/** One record per combined trial: the primary record of each group. */
export function uniqueTrials(rows: Trial[]): Trial[] {
  return rows.filter(t => t.is_primary !== false);
}
/** Map record IDs to the record shown for their group (used by drug profiles). */
export function primaryOf(trialsById: Map<string, Trial>, t: Trial): Trial {
  return (t.group_id && trialsById.get(t.group_id)) || t;
}
export function drugHref(id: string): string {
  return `/drugs/?id=${encodeURIComponent(id)}`;
}

/* ---------- Change-history helpers ---------- */
export function fieldLabel(rawPath: string): string {
  const parts = rawPath.replace(/^source\./, '').split('.')
    .filter(p => p && p !== 'protocolSection' && !/^\d+$/.test(p))
    .map(p => p.replace(/Module$/, '').replace(/Struct$/, '').replace(/Info$/, ''));
  return parts.slice(-2).map(humanize).join(' › ') || 'Record';
}
const NORMALIZED_LABELS: Record<string, string> = {
  status: 'Status', title: 'Title', sponsor: 'Sponsor', sponsor_type: 'Sponsor type', phase: 'Phase',
  conditions: 'Conditions', interventions: 'Interventions', study_type: 'Study type', start_date: 'Start date',
  completion_date: 'Completion date', first_posted: 'First posted', last_updated: 'Last updated',
  country_names: 'Countries', source_url: 'Source link',
};
export function changedLabels(item: HistoryItem): string[] {
  const labels = item.changed_fields.filter(f => f.startsWith('source.') && !f.includes('derivedSection')).map(fieldLabel);
  const fallback = item.changed_fields.filter(f => NORMALIZED_LABELS[f]).map(f => NORMALIZED_LABELS[f]);
  return [...new Set(labels.length ? labels : fallback)];
}
function summarize(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) {
    if (!value.length) return '—';
    return value.map(v => (v && typeof v === 'object' ? Object.values(v as Obj).filter(x => typeof x !== 'object').map(String).join(' · ') : String(v))).join('; ');
  }
  if (typeof value === 'object') return Object.entries(value as Obj).map(([k, v]) => `${humanize(k)}: ${summarize(v)}`).join(', ');
  const s = String(value);
  return /^[A-Z][A-Z0-9_]+$/.test(s) ? humanize(s) : s;
}
function flattenLeaves(value: unknown, prefix = '', out: Map<string, string> = new Map()): Map<string, string> {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    for (const [k, v] of Object.entries(value as Obj)) flattenLeaves(v, prefix ? `${prefix}.${k}` : k, out);
  } else if (prefix) out.set(prefix, summarize(value));
  return out;
}
export function computeDiff(prev: Obj | null | undefined, cur: Obj | undefined): FieldChange[] {
  if (!prev || !cur) return [];
  const a = flattenLeaves(obj(prev.raw)); const b = flattenLeaves(obj(cur.raw));
  const keys = [...new Set([...a.keys(), ...b.keys()])].filter(k => !k.startsWith('derivedSection'));
  return keys.filter(k => a.get(k) !== b.get(k)).map(k => ({ label: fieldLabel(k), before: a.get(k) ?? '—', after: b.get(k) ?? '—' }));
}

/** The changed fields of a history entry. */
export function diffOf(h: HistoryItem): FieldChange[] {
  return h.diff ?? computeDiff(h.previous, h.current);
}

/* ---------- CSV ---------- */
export const TRIAL_EXPORT_HEADERS = ['Trial ID', 'NCT ID', 'CTIS ID', 'EudraCT ID', 'Title', 'Status', 'Phase', 'Sponsor', 'Sponsor type', 'Drugs', 'Conditions', 'Interventions', 'Study type', 'Start date', 'Completion date', 'First posted', 'Last updated', 'Countries', 'Link', 'Registry', 'Other registry IDs'];

/** One spreadsheet row per trial, in the TRIAL_EXPORT_HEADERS order. */
export function trialExportRows(rows: Trial[], drugNames: Map<string, string>): string[][] {
  const ids = (t: Trial, reg: string) => registrationsOf(t).filter(r => r.registry === reg).map(r => r.id).join('; ');
  return rows.map(t => [
    t.registry_id, ids(t, 'ClinicalTrials.gov'), ids(t, 'CTIS'), ids(t, 'EudraCT'), t.title, humanize(t.status), phaseLabel(t.phase), t.sponsor, sponsorTypeLabel(t.sponsor_type),
    (t.drug_ids || []).map(id => drugNames.get(id) || id).join('; '),
    t.conditions.join('; '), t.interventions.map(i => `${str(i.name)} (${humanize(str(i.type))})`).join('; '),
    humanize(t.study_type), t.start_date || '', t.completion_date || '', t.first_posted || '', t.last_updated || '', t.country_names.join('; '), t.source_url || '',
    t.registry, registrationsOf(t).filter(r => NATIONAL_REGISTRIES.includes(r.registry)).map(r => `${r.registry} ${r.id}`).join('; '),
  ]);
}

export function downloadCsv(rows: Trial[], drugNames: Map<string, string>, filename = 'fertility_trials.csv') {
  const headers = ['Trial ID', 'NCT ID', 'CTIS ID', 'EudraCT ID', 'Title', 'Status', 'Phase', 'Sponsor', 'Sponsor type', 'Drugs', 'Conditions', 'Interventions', 'Study type', 'Start date', 'Completion date', 'First posted', 'Last updated', 'Countries', 'Link', 'Registry', 'Other registry IDs'];
  const quote = (v: unknown) => `"${String(v ?? '').replaceAll('"', '""')}"`;
  const ids = (t: Trial, reg: string) => registrationsOf(t).filter(r => r.registry === reg).map(r => r.id).join('; ');
  const lines = rows.map(t => [
    t.registry_id, ids(t, 'ClinicalTrials.gov'), ids(t, 'CTIS'), ids(t, 'EudraCT'), t.title, humanize(t.status), phaseLabel(t.phase), t.sponsor, sponsorTypeLabel(t.sponsor_type),
    (t.drug_ids || []).map(id => drugNames.get(id) || id).join('; '),
    t.conditions.join('; '), t.interventions.map(i => `${str(i.name)} (${humanize(str(i.type))})`).join('; '),
    humanize(t.study_type), t.start_date, t.completion_date, t.first_posted, t.last_updated, t.country_names.join('; '), t.source_url,
    t.registry, registrationsOf(t).filter(r => NATIONAL_REGISTRIES.includes(r.registry)).map(r => `${r.registry} ${r.id}`).join('; '),
  ].map(quote).join(','));
  const blob = new Blob(['﻿' + [headers.map(quote).join(','), ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = filename; link.click();
  URL.revokeObjectURL(url);
}


/**
 * useState that remembers its value in this browser (localStorage), so filters, sort and page
 * survive opening a trial and coming back, reloading, or returning another day.
 * The first render uses the default (the page is pre-rendered), then the saved value is applied.
 */
export function usePersistentState<T>(key: string, initial: T): [T, (v: T | ((prev: T) => T)) => void] {
  const storageKey = `ftt:${key}`;
  const [value, setValue] = useState<T>(initial);
  const loaded = useRef(false);
  useEffect(() => {
    loaded.current = false;
    try {
      const saved = window.localStorage.getItem(storageKey);
      setValue(saved !== null ? (JSON.parse(saved) as T) : initial);
    } catch { /* storage unavailable: keep the default */ }
    loaded.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storageKey]);
  useEffect(() => {
    if (!loaded.current) return;
    try { window.localStorage.setItem(storageKey, JSON.stringify(value)); } catch { /* ignore */ }
  }, [storageKey, value]);
  return [value, setValue];
}

/* ---------- Company news (news.json, written by the news agent) ---------- */
export type NewsUpcoming = { when: string; by: string; text: string; past?: boolean };
export type NewsItem = {
  id: string; company: string; title: string; url: string; date: string | null; source: 'press' | 'investor' | 'newswire' | 'alternative';
  summary: string; kinds: string[];
  /** Trials named in the article (by number or acronym) and how. */ trial_ids: string[]; trial_how?: Record<string, string>;
  /** The company's own trials of a drug the article names. */ related_trial_ids: string[];
  drug_ids: string[]; drug_terms?: Record<string, string>;
  upcoming: NewsUpcoming[]; found_at: string;
  /** How much the article matters (rule-based, with the reason shown). */ impact?: 'high' | 'medium' | 'low'; impact_reason?: string;
  /** Short summary from the article's own sentences: what happened + up to 3 key facts. */ brief?: { what: string; points: string[] };
  /** Full text, kept only for the company's own press releases (other publishers are linked). */
  full?: Array<{ h?: number; t: string }> | null;
  /** The release page could not be read (e.g. "HTTP 403"): matched on its headline only, summary added when it can be read. */
  headline_only?: string;
  translated?: boolean; original_title?: string;
};
export type RegistryMilestone = {
  trial_id: string; group_id: string; title: string; sponsor: string; sponsor_type?: string; drug_ids: string[];
  event: string; date: string; estimated: boolean; source: string;
};
export type NewsPage = { url: string; kind: string; method: string | null; found: number; error: string | null; status?: string; alternative?: boolean; note?: string };
export type NewsCompany = { company: string; pages: NewsPage[]; listed: number; read: number; matched: number; unread?: number; status: string; note?: string | null; via?: string;
  /** Investor decks found on its investor pages, read tonight, and lines kept. */ decks?: { found: number; read: number; facts: number; error?: string; skipped?: { url: string; why: string }[] } };
export type NewsRun = { started_at: string; completed_at: string; duration_s: number; fetched: boolean; sites_read_at?: string | null; companies: number; with_pages: number; ok: number; failed: number; listed: number; read: number; new_matches: number; items: number; decks_read?: number; decks?: number; deck_facts?: number };
/** A line from an investor presentation that names a tracked drug or trial (slide number + the deck's link). */
export type DeckFact = { page: number; text: string; drug_ids: string[]; trial_ids: string[]; related_trial_ids: string[]; phase?: string; upcoming?: NewsUpcoming[] };
export type Deck = { id: string; company: string; title: string; kind?: 'presentation' | 'report'; url: string; date: string | null; pages: number; image_pages: number; drug_ids: string[]; trial_ids: string[]; facts: DeckFact[]; read_at: string };
export type NewsData = { generated_at: string; run: NewsRun; runs: NewsRun[]; companies: NewsCompany[]; items: NewsItem[]; registry_upcoming: RegistryMilestone[]; decks?: Deck[]; programmes?: Programme[] };

/** One sentence from a company press release or investor deck about a fertility development programme. */
export type ProgrammeMention = { text: string; url: string; title: string; date: string | null; kind: string; page?: number;
  phase: string | null; milestone: string | null; results: boolean; drug_ids: string[]; trial_ids: string[]; codes: string[]; indications: string[] };
/** A fertility development programme as companies report it (backend/app/programmes.py), registered or not. */
export type Programme = { id: string; company: string; name: string; undisclosed: boolean; drug_ids: string[]; drug_names: string[];
  registered_trial_ids: string[]; phase: string | null; indications: string[];
  latest: { date: string | null; milestone: string | null; text: string; url: string; title: string; kind: string };
  milestone: { date: string | null; milestone: string; url: string; title: string } | null; unregistered_results: number; mentions: ProgrammeMention[] };

/** A drug's clinical results that companies reported without naming a registered trial. */
export function unregisteredResultsFor(news: NewsData | null | undefined, drugId: string) {
  return (news?.programmes || []).flatMap(p => p.mentions.filter(m => m.results && !m.trial_ids.length && m.drug_ids.includes(drugId))
    .map(m => ({ ...m, company: p.company, programme: p.name, programmeId: p.id })))
    .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
}

/** The news file: undefined while it loads, null when it has not been published. */
export function useNews(): NewsData | null | undefined {
  const [news, setNews] = useState<NewsData | null | undefined>(undefined);
  useEffect(() => { loadJson<NewsData>('news').then(setNews).catch(() => setNews(null)); }, []);
  return news;
}

/** One forward-looking line: from a company article or from a registry date. */
export type UpcomingRow = { key: string; when: string; sort: string; text: string; source: 'company' | 'registry' | 'editor'; trialId?: string; item?: NewsItem; estimated?: boolean; link?: { label: string; url: string } | null; addedId?: number;
  /** A date said on an investor slide. */ deck?: { company: string; url: string; page: number } };

/** One deck with only the lines that concern the trial or drug being viewed. */
export type DeckView = { deck: Deck; facts: DeckFact[] };

function deckViews(news: NewsData | null | undefined, keep: (f: DeckFact) => boolean): DeckView[] {
  return (news?.decks || []).map(deck => ({ deck, facts: deck.facts.filter(keep) })).filter(v => v.facts.length);
}

function deckAhead(views: DeckView[]): UpcomingRow[] {
  return views.flatMap(v => v.facts.flatMap(f => (f.upcoming || []).filter(u => !u.past && u.by >= new Date().toISOString().slice(0, 10)).map((u, n) => ({
    key: `${v.deck.id}-${f.page}-${n}`, when: u.when, sort: u.by, text: f.text, source: 'company' as const, deck: { company: v.deck.company, url: v.deck.url, page: f.page } }))));
}

export function decksForTrial(news: NewsData | null | undefined, trial: Trial): DeckView[] {
  const ids = new Set([trial.registry_id, ...(trial.registrations || []).map(r => r.id)]);
  return deckViews(news, f => f.trial_ids.some(t => ids.has(t)) || f.related_trial_ids.some(t => ids.has(t)));
}

export function decksForDrug(news: NewsData | null | undefined, drugId: string): DeckView[] {
  return deckViews(news, f => f.drug_ids.includes(drugId));
}

export function newsForTrial(news: NewsData | null | undefined, trial: Trial) {
  if (!news) return { direct: [] as NewsItem[], related: [] as NewsItem[], upcoming: [] as UpcomingRow[] };
  const ids = new Set([trial.registry_id, ...(trial.registrations || []).map(r => r.id)]);
  const group = trial.group_id || trial.registry_id;
  const direct = news.items.filter(i => i.trial_ids.some(t => ids.has(t)));
  const related = news.items.filter(i => !direct.includes(i) && i.related_trial_ids.some(t => ids.has(t)));
  const upcoming: UpcomingRow[] = [
    ...[...direct, ...related].flatMap(i => i.upcoming.filter(u => !u.past).map((u, n) => ({ key: `${i.id}-${n}`, when: u.when, sort: u.by, text: u.text, source: 'company' as const, item: i }))),
    ...news.registry_upcoming.filter(m => m.group_id === group || ids.has(m.trial_id)).map(m => ({ key: `${m.trial_id}-${m.event}`, when: fmtMonth(m.date), sort: m.date, text: m.event, source: 'registry' as const, trialId: m.trial_id, estimated: m.estimated })),
    ...deckAhead(decksForTrial(news, trial)),
  ].sort((a, b) => a.sort.localeCompare(b.sort));
  return { direct, related, upcoming };
}

export function newsForDrug(news: NewsData | null | undefined, drugId: string) {
  if (!news) return { items: [] as NewsItem[], upcoming: [] as UpcomingRow[] };
  const items = news.items.filter(i => i.drug_ids.includes(drugId));
  const upcoming: UpcomingRow[] = [
    ...items.flatMap(i => i.upcoming.filter(u => !u.past).map((u, n) => ({ key: `${i.id}-${n}`, when: u.when, sort: u.by, text: u.text, source: 'company' as const, item: i }))),
    ...oneMilestonePerTrial(news.registry_upcoming.filter(m => m.drug_ids.includes(drugId))).map(m => ({ key: `${m.trial_id}-${m.event}`, when: fmtMonth(m.date), sort: m.date, text: `${m.event} · ${m.title}`, source: 'registry' as const, trialId: m.trial_id, estimated: m.estimated })),
    ...deckAhead(decksForDrug(news, drugId)),
  ].sort((a, b) => a.sort.localeCompare(b.sort));
  return { items, upcoming };
}

export function fmtMonth(d: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(d || '');
  if (!m) return d;
  return `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]} ${m[1]}`;
}

/** The main-results date of each trial (its study completion only when no primary completion is given). */
export function oneMilestonePerTrial(rows: RegistryMilestone[]): RegistryMilestone[] {
  const best = new Map<string, RegistryMilestone>();
  for (const m of rows) {
    const cur = best.get(m.group_id);
    if (!cur || (m.event.startsWith('Primary') && !cur.event.startsWith('Primary'))) best.set(m.group_id, m);
  }
  return [...best.values()];
}

/* ---------- Companies (companies.json: one company per sponsor, however the registries spell it) ---------- */
export type Company = {
  id: string; name: string; type: string; industry: boolean; spellings: string[];
  trial_ids: string[]; collab_trial_ids: string[]; active: number;
  drugs: Array<{ id: string; name: string; trials: number }>; phases: Record<string, number>; countries: string[];
  first_year: string | null; last_update: string | null; website: string; press_pages: string[]; investor_pages: string[];
  note: string; in_sheet: boolean;
};

export function useCompanies() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  useEffect(() => { loadJson<Company[]>('companies').then(setCompanies).catch(() => setCompanies([])); }, []);
  return companies;
}

export const companyHref = (id: string) => `/company/?id=${encodeURIComponent(id)}`;

/* ---------- Saved searches (trials page filters) ---------- */
export type SearchSpec = { query?: string; registry?: string; sponsorType?: string; status?: string; phase?: string; sponsor?: string; drug?: string };

/** Same filters as the trials page, for the watchlist and the weekly digest. */
export function matchesSearch(t: Trial, s: SearchSpec, drugNames: Map<string, string>): boolean {
  const regs = registrationsOf(t);
  if (s.registry && !regs.some(r => r.registry === s.registry)) return false;
  if (s.sponsorType && sponsorGroup(t.sponsor_type) !== s.sponsorType) return false;
  if (s.status && t.status !== s.status) return false;
  if (s.phase && !(t.phase || []).includes(s.phase)) return false;
  if (s.sponsor && t.sponsor !== s.sponsor) return false;
  if (s.drug && !(t.drug_ids || []).includes(s.drug)) return false;
  if (s.query) {
    const q = s.query.trim().toLowerCase();
    const text = [...regs.map(r => r.id), t.title, t.sponsor, ...t.conditions, ...(t.inclusion_indications || []).map(x => x.term), ...t.interventions.map(i => str(i.name)), ...(t.drug_ids || []).map(id => drugNames.get(id) || '')].join(' ').toLowerCase();
    if (!text.includes(q)) return false;
  }
  return true;
}

/** Put a saved search back into the trials page filters (stored in this browser). */
export function restoreSearch(s: SearchSpec) {
  const keys = ['query', 'registry', 'sponsorType', 'status', 'phase', 'sponsor', 'drug'] as const;
  try {
    for (const k of keys) window.localStorage.setItem(`ftt:trials.${k}`, JSON.stringify(s[k] || ''));
    window.localStorage.setItem('ftt:trials.page', '0');
  } catch { /* storage unavailable */ }
}
