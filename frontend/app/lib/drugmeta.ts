/**
 * Drug profile logic shared by the list and the profile page:
 * field resolution (edit > research > automatic), development stage, approvals,
 * milestones/results merging, trial participants and continents.
 */
import type { Drug, Milestone, ResultRow, SourceRef, Trial } from './data';
import { ACTIVE_STATUSES, path, str } from './data';
import type { Edit, Item } from './editing';
import { isRemoved } from './editing';

export type FieldDef = { key: string; label: string; group: 'identity' | 'science' | 'regulatory' | 'evidence'; multiline?: boolean; list?: boolean };
export const FIELDS: FieldDef[] = [
  { key: 'inn', label: 'INN (generic name)', group: 'identity' },
  { key: 'alias', label: 'Aliases & research codes', group: 'identity', list: true },
  { key: 'brand_name', label: 'Brand names', group: 'identity', list: true },
  { key: 'company', label: 'Company (originator)', group: 'identity' },
  { key: 'lead_sponsor', label: 'Top industry trial sponsor', group: 'identity' },
  { key: 'api', label: 'Active ingredient (API)', group: 'identity' },
  { key: 'candidate', label: 'Candidate type', group: 'identity' },
  { key: 'parent', label: 'Similar / parent drug', group: 'identity', list: true },
  { key: 'therapy_class', label: 'Therapy class', group: 'science' },
  { key: 'therapy_subclass', label: 'Therapy subclass', group: 'science' },
  { key: 'modality', label: 'Modality', group: 'science' },
  { key: 'moa', label: 'Mechanism of action', group: 'science', list: true },
  { key: 'roa', label: 'Route of administration', group: 'science', list: true },
  { key: 'indication', label: 'Approved indications', group: 'science', list: true },
  { key: 'atc', label: 'ATC code', group: 'science', list: true },
  { key: 'phase', label: 'Highest phase', group: 'regulatory' },
  { key: 'approved', label: 'Approved', group: 'regulatory' },
  { key: 'approval_date', label: 'First approval', group: 'regulatory' },
  { key: 'regulatory_status', label: 'Regulatory status', group: 'regulatory', multiline: true },
  { key: 'designations', label: 'Designations', group: 'regulatory', multiline: true },
  { key: 'patents', label: 'Patents & exclusivity', group: 'regulatory', multiline: true },
  { key: 'anticipated_launch', label: 'Launch / market', group: 'regulatory', multiline: true },
  { key: 'efficacy_signal', label: 'Efficacy signal', group: 'evidence', multiline: true },
  { key: 'safety_signal', label: 'Safety signal', group: 'evidence', multiline: true },
];
export const FIELD_LABELS: Record<string, string> = Object.fromEntries([
  ...FIELDS.map(f => [f.key, f.label]), ['summary', 'Product summary'], ['classification', 'Classification'],
]);

/** Sections an editor can mark as checked, as check:<key>. */
export const SECTION_CHECKS: Array<[string, string]> = [['summary', 'Product summary'], ['section:milestones', 'Milestones'], ['section:news', 'Company news'], ['section:upcoming', 'Coming up'], ['section:efficacy', 'Efficacy results'], ['section:safety', 'Safety results'], ['section:trials', 'Trial list'], ['section:label', 'FDA label information']];

export type Origin = 'edited' | 'research' | 'auto' | 'none' | 'removed';
export type Resolved = { value: unknown; origin: Origin; sources: SourceRef[]; sourceText: string; edit?: Edit };

const empty = (v: unknown) => v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0);

/** Latest edit wins; an edit with value null means "reset" and falls through to research / automatic values. */
export function resolveField(drug: Drug, key: string, latest?: Edit): Resolved {
  if (latest && isRemoved(latest.value)) return { value: null, origin: 'removed', sources: [], sourceText: latest.note || `Removed by ${latest.editor}`, edit: latest };
  if (latest && !empty(latest.value)) return { value: latest.value, origin: 'edited', sources: [], sourceText: latest.note || `Edited by ${latest.editor}`, edit: latest };
  const r = drug.research;
  if (r && !empty(r.fields?.[key])) return { value: r.fields[key], origin: 'research', sources: r.sources?.[key] || [], sourceText: '' };
  const a = drug.auto?.[key];
  if (a && !empty(a.value)) return { value: a.value, origin: 'auto', sources: [], sourceText: a.source };
  return { value: null, origin: 'none', sources: [], sourceText: '' };
}

/* ---------- Development stage ---------- */
export const STAGES = ['Phase 1', 'Phase 2', 'Phase 3', 'Approved'] as const;
export type Stage = typeof STAGES[number] | 'Phase 4' | 'Not stated';

function trialPhaseRank(t: Trial): number {
  const p = (t.phase || []).join(' ').toUpperCase();
  if (/PHASE4|PHASE 4/.test(p)) return 4;
  if (/PHASE3|PHASE 3/.test(p)) return 3;
  if (/PHASE2|PHASE 2/.test(p)) return 2;
  if (/PHASE1|PHASE 1/.test(p)) return 1;
  return 0;
}

export type Approvals = { us: boolean; eu: boolean; other: boolean; text: string };
export function approvalsOf(drug: Drug, approvedValue: unknown): Approvals {
  const v = str(approvedValue).toLowerCase();
  const inside = v.match(/\(([^)]*)\)/)?.[1] || '';
  const us = Boolean(drug.fda) || (/\bus\b/.test(inside) && !inside.includes('outside'));
  const eu = /\beu\b/.test(inside);
  const other = !us && !eu && v.startsWith('yes');
  const text = us && eu ? 'Approved · US & EU' : us ? 'Approved · US' : eu ? 'Approved · EU' : other ? 'Approved (outside US/EU)' : '';
  return { us, eu, other, text };
}

/** Stage index 0..3 for the stage bar (Phase 1, 2, 3, Approved); -1 when unknown. */
export function stageOf(drug: Drug, trials: Trial[], phaseValue: unknown, approvedValue: unknown): { index: number; label: string; fromTrials: boolean } {
  const ap = approvalsOf(drug, approvedValue);
  const pv = str(phaseValue).toLowerCase();
  if (ap.us || ap.eu || ap.other || pv.includes('approved') || pv.includes('marketed')) return { index: 3, label: 'Approved', fromTrials: false };
  const explicit = pv.match(/phase\s*([123])/);
  if (explicit) return { index: Number(explicit[1]) - 1, label: `Phase ${explicit[1]}`, fromTrials: false };
  const top = Math.max(0, ...trials.map(trialPhaseRank));
  if (top >= 4) return { index: 3, label: 'Phase 4 trials (marketed)', fromTrials: true };
  if (top === 0) return { index: -1, label: 'Phase not stated', fromTrials: true };
  return { index: top - 1, label: `Phase ${top}`, fromTrials: true };
}

/* ---------- Milestones & results ---------- */
export type MilestoneRow = Milestone & { key: string; added?: Item; upcoming: boolean };
export type ResultEntry = ResultRow & { key: string; added?: Item };

const today = () => new Date().toISOString().slice(0, 10);
export const milestoneKey = (m: Milestone) => `m:${m.date}:${m.title}`.slice(0, 120);
export const resultKey = (r: ResultRow) => `r:${r.kind}:${r.trial}:${r.endpoint}`.slice(0, 120);

export function milestonesOf(drug: Drug, items: Item[], hidden: Set<string>): MilestoneRow[] {
  const t = today();
  const rows: MilestoneRow[] = [
    ...(drug.research?.milestones || []).map(m => ({ ...m, key: milestoneKey(m) })),
    ...items.filter(i => !i.hidden).map(i => {
      const m = i.data as unknown as Milestone;
      return { ...m, date: m.date || '', key: `item:${i.id}`, added: i };
    }),
  ].filter(m => !hidden.has(m.key)).map(m => ({ ...m, upcoming: m.status === 'expected' || (Boolean(m.date) && m.date > t) }));
  return rows.sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'));
}

export function resultsOf(drug: Drug, items: Item[], hidden: Set<string>): ResultEntry[] {
  return [
    ...(drug.research?.results || []).map(r => ({ ...r, key: resultKey(r) })),
    ...items.filter(i => !i.hidden).map(i => ({ ...(i.data as unknown as ResultRow), key: `item:${i.id}`, added: i })),
  ].filter(r => !hidden.has(r.key));
}

/** Research rows hidden by an editor are stored as edits named "hide:<key>" with value true. */
export function hiddenKeys(edits: Edit[]): Set<string> {
  const latest = new Map<string, unknown>();
  for (const e of edits) if (e.field.startsWith('hide:') && !latest.has(e.field)) latest.set(e.field, e.value);
  return new Set([...latest].filter(([, v]) => v === true).map(([k]) => k.slice(5)));
}

export function nextMilestone(rows: MilestoneRow[]): MilestoneRow | undefined {
  return rows.find(m => m.upcoming);
}

/* ---------- Trials ---------- */
export function participantsOf(t: Trial): number | null {
  const raw = t.raw || {};
  const n = path(raw, 'protocolSection.designModule.enrollmentInfo.count') ?? path(raw, 'overview.totalNumberEnrolled');
  if (typeof n === 'number' && n > 0) return n;
  const fields = (raw as { fields?: unknown }).fields;
  if (Array.isArray(fields)) {
    const row = fields.find(r => Array.isArray(r) && (r[1] === 'F.4.2.2' || r[1] === 'F.4.1'));
    const v = Number(Array.isArray(row?.[3]) ? row[3][0] : NaN);
    if (v > 0) return v;
  }
  return null;
}

const CONTINENTS: Record<string, string[]> = {
  'Europe': ['Austria', 'Belgium', 'Bulgaria', 'Croatia', 'Czechia', 'Denmark', 'Estonia', 'Finland', 'France', 'Germany', 'Greece', 'Hungary', 'Iceland', 'Ireland', 'Italy', 'Kosovo', 'Netherlands', 'Norway', 'Poland', 'Portugal', 'Russia', 'Serbia', 'Slovenia', 'Spain', 'Sweden', 'Switzerland', 'Ukraine', 'United Kingdom', 'Romania', 'Slovakia', 'Lithuania', 'Latvia', 'Luxembourg', 'Malta', 'Cyprus', 'Belarus', 'Bosnia and Herzegovina', 'North Macedonia', 'Albania', 'Montenegro', 'Moldova', 'Georgia', 'Armenia'],
  'North America': ['United States', 'Canada', 'Mexico', 'Antigua and Barbuda', 'Cuba', 'Puerto Rico', 'Guatemala', 'Panama', 'Costa Rica', 'Dominican Republic', 'Jamaica'],
  'South America': ['Argentina', 'Brazil', 'Chile', 'Colombia', 'Peru', 'Venezuela', 'Ecuador', 'Uruguay', 'Paraguay', 'Bolivia'],
  'Asia': ['Bangladesh', 'China', 'Hong Kong', 'India', 'Indonesia', 'Japan', 'Kazakhstan', 'Malaysia', 'Nepal', 'Pakistan', 'Singapore', 'South Korea', 'Taiwan', 'Thailand', 'Vietnam', 'Philippines', 'Sri Lanka', 'Uzbekistan', 'Mongolia', 'Cambodia', 'Myanmar'],
  'Middle East': ['Bahrain', 'Iran', 'Iraq', 'Israel', 'Jordan', 'Lebanon', 'Qatar', 'Saudi Arabia', 'Syria', 'Turkey (Türkiye)', 'Turkey', 'United Arab Emirates', 'Yemen', 'Kuwait', 'Oman', 'Palestine'],
  'Africa': ['Algeria', 'Egypt', 'Nigeria', 'Uganda', 'South Africa', 'Kenya', 'Morocco', 'Tunisia', 'Ethiopia', 'Ghana', 'Tanzania', 'Cameroon', 'Sudan'],
  'Oceania': ['Australia', 'New Zealand', 'New Caledonia', 'Fiji'],
};
const CONTINENT_OF = new Map(Object.entries(CONTINENTS).flatMap(([c, list]) => list.map(n => [n, c] as const)));
export const CONTINENT_NAMES = Object.keys(CONTINENTS);
export function continentsOf(t: Trial): string[] {
  return [...new Set(t.country_names.map(c => CONTINENT_OF.get(c) || 'Other'))];
}

export const isRecruiting = (t: Trial) => t.status === 'RECRUITING' || t.status === 'ENROLLING_BY_INVITATION';
export const isActive = (t: Trial) => ACTIVE_STATUSES.includes(t.status);

export const CLASSIFICATIONS: Array<{ value: string; label: string; help: string }> = [
  { value: 'drug', label: 'Drug', help: 'A named medicine — counted in drug statistics' },
  { value: 'unspecified', label: 'Unspecified product', help: 'A drug class or unnamed product (e.g. "GnRH agonist")' },
  { value: 'supplement', label: 'Supplement', help: 'Vitamin, nutraceutical or supplement' },
  { value: 'not_drug', label: 'Not a drug', help: 'Procedure, device or placebo listed as an intervention' },
  { value: 'not_fertility', label: 'Not fertility-related', help: 'Drug present but not used for fertility' },
];
export function defaultClassification(d: Drug): string {
  if (d.generic) return 'unspecified';
  if (/supplement|vitamin|antioxidant|nutraceutical/i.test(d.cls)) return 'supplement';
  return 'drug';
}
