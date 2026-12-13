'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { Drug, SourceRef, Trial } from '../lib/data';
import { PAGE_SIZE, downloadCsv, drugHref, fmtDate, humanize, newsForDrug, phaseLabel, primaryOf, sponsorGroup, sponsorTypeLabel, str, useNews, usePersistentState } from '../lib/data';
import { NewsList, UpcomingList } from './News';
import { useEditing, valueText } from '../lib/editing';
import {
  CLASSIFICATIONS, CONTINENT_NAMES, FIELDS, FIELD_LABELS, STAGES, approvalsOf, continentsOf, defaultClassification,
  hiddenKeys, isActive, isRecruiting, milestonesOf, nextMilestone, participantsOf, resolveField, resultsOf, stageOf,
} from '../lib/drugmeta';
import type { FieldDef, MilestoneRow, Origin, ResultEntry } from '../lib/drugmeta';
import { AddItemModal, EditFieldModal, HistoryList, Modal } from './Editing';
import { trialHref } from './TrialDetail';
import { BackIcon, BarList, DownloadIcon, ExternalIcon, Facts, Metric, Pager, RegistryIds, SearchIcon, Section, StatusPill, YearColumns } from './ui';
import type { BarDatum } from './ui';

const PencilIcon = () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4" /></svg>;

const PHASE_ORDER = ['Early 1', '1', '1/2', '2', '2/3', '3', '4', 'N/A', '—'];
function phaseKey(t: Trial): string {
  const label = phaseLabel(t.phase);
  return label.startsWith('Phase ') ? label.slice(6) : label;
}
const phaseName = (p: string) => (p === 'N/A' ? 'Not applicable' : p === '—' ? 'Not stated' : `Phase ${p}`);
function countBy<T>(items: T[], key: (item: T) => string | string[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const it of items) {
    const k = key(it);
    for (const v of Array.isArray(k) ? k : [k]) if (v) m.set(v, (m.get(v) || 0) + 1);
  }
  return m;
}
const ranked = (m: Map<string, number>): BarDatum[] => [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([label, value]) => ({ label, value }));
const ORIGIN_TEXT: Record<Origin, string> = { edited: 'Edited', research: 'Researched', auto: 'Automatic', none: '' };

export function StageBar({ index, label }: { index: number; label?: string }) {
  return <div className="stagebar" title={label} aria-label={`Development stage: ${label || 'unknown'}`}>
    {STAGES.map((s, i) => <div key={s} className={`stage-seg ${i <= index ? 'on' : ''} ${i === index ? 'cur' : ''}`}><span>{s === 'Approved' ? 'Approved' : s.replace('Phase ', 'P')}</span></div>)}
  </div>;
}

function Sources({ refs, text }: { refs: SourceRef[]; text: string }) {
  if (!refs.length && !text) return null;
  return <div className="src">{refs.map((r, i) => <a key={i} href={r.url} target="_blank" rel="noreferrer">{r.label}<ExternalIcon /></a>)}{text && <span>{text}</span>}</div>;
}

function FieldValue({ value }: { value: unknown }) {
  if (Array.isArray(value)) return <div className="chips">{value.map((v, i) => <span key={i} className="chip">{String(v)}</span>)}</div>;
  return <>{valueText(value)}</>;
}

export function DrugProfile({ drug, trialsById, drugsById }: { drug: Drug; trialsById: Map<string, Trial>; drugsById: Map<string, Drug> }) {
  const ed = useEditing();
  const canEdit = ed.configured && Boolean(ed.email);
  const edits = ed.editsFor(drug.id);
  const latest = (field: string) => ed.latest(drug.id, field);
  const [editing, setEditing] = useState<{ field: string; label: string; current: unknown; multiline?: boolean } | null>(null);
  const [adding, setAdding] = useState<'milestone' | 'result' | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [msFilter, setMsFilter] = usePersistentState<'all' | 'upcoming' | 'past'>(`drug.${drug.id}.milestones`, 'all');
  const [showFullLabel, setShowFullLabel] = useState(false);
  const news = useNews();
  const drugNews = newsForDrug(news, drug.id);
  useEffect(() => { window.scrollTo(0, 0); }, [drug.id]);

  // One entry per combined trial (a trial registered on CT.gov and CTIS counts once).
  const trials = useMemo(() => [...new Map(drug.trial_ids.map(id => trialsById.get(id)).filter((t): t is Trial => Boolean(t)).map(t => primaryOf(trialsById, t)).map(t => [t.registry_id, t])).values()], [drug, trialsById]);

  const field = (key: string) => resolveField(drug, key, latest(key));
  const stage = stageOf(drug, trials, field('phase').value, field('approved').value);
  const approvals = approvalsOf(drug, field('approved').value);
  const hidden = hiddenKeys(edits);
  const milestones = milestonesOf(drug, ed.itemsFor(drug.id, 'milestone'), hidden);
  const results = resultsOf(drug, ed.itemsFor(drug.id, 'result'), hidden);
  const next = nextMilestone(milestones);
  const lastPast = [...milestones].reverse().find(m => !m.upcoming);
  const classification = str(latest('classification')?.value) || defaultClassification(drug);
  const classInfo = CLASSIFICATIONS.find(c => c.value === classification) || CLASSIFICATIONS[0];
  const summaryEdit = latest('summary');
  const summary = summaryEdit && summaryEdit.value ? str(summaryEdit.value) : drug.about;

  const industry = trials.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const sponsorCount = new Set(trials.map(t => t.sponsor).filter(Boolean)).size;
  const recruiting = trials.filter(isRecruiting).length;
  const active = trials.filter(isActive).length;
  const fda = drug.fda;
  const drugNames = new Map([...drugsById.values()].map(d => [d.id, d.name]));
  const openEdit = (f: { key: string; label: string; multiline?: boolean }, current: unknown) => setEditing({ field: f.key, label: f.label, current, multiline: f.multiline });
  const hideRow = async (key: string, added?: { id: number }) => {
    if (!window.confirm('Hide this entry from the profile? It stays in the edit history and can be restored by the site owner.')) return;
    if (added) await ed.setItemHidden(added.id, true); else await ed.saveEdit(drug.id, `hide:${key}`, true);
  };
  const otherNames = (() => {
    const seen = new Set([drug.name.toLowerCase()]);
    const out: string[] = [];
    for (const raw of [...(fda?.brand_names || []), ...drug.names_seen]) {
      const n = raw.replace(/[®™]/g, '').replace(/\s+/g, ' ').trim();
      if (!n || n.length > 32 || /\d/.test(n) || /[+;]/.test(n) || seen.has(n.toLowerCase())) continue;
      seen.add(n.toLowerCase()); out.push(n);
    }
    return out.slice(0, 10);
  })();
  const filled = FIELDS.filter(f => field(f.key).origin !== 'none').length;

  return <>
    <div className="crumbs"><Link href="/drugs/"><BackIcon /> All drugs</Link></div>

    {/* ---------- Header ---------- */}
    <section className="card profile-head">
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <span className={`tag ${classification === 'drug' ? '' : 'plain'}`} title={classInfo.help}>{classInfo.label}</span>
          {drug.cls && <span className="tag plain">{drug.cls}</span>}
          {canEdit && <select className="field compact" value={classification} aria-label="Classification" onChange={e => ed.saveEdit(drug.id, 'classification', e.target.value === defaultClassification(drug) ? null : e.target.value)}>
            {CLASSIFICATIONS.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select>}
        </div>
        <h2>{drug.name}</h2>
        <div className="status-line">
          <span className={`pill ${stage.index === 3 ? 'green' : stage.index >= 0 ? 'blue' : ''}`}>{stage.label}</span>
          {approvals.text && <span className="t-meta">{approvals.text}</span>}
          <span className="t-meta">{next ? <>Next: <strong>{next.label}</strong> — {next.title}</> : lastPast ? <>Latest milestone: {lastPast.label} — {lastPast.title}</> : 'No milestones recorded yet'}</span>
        </div>
        <div className="summary">
          {summary ? <p className="lead">{summary}</p> : <p className="lead t-meta">No product summary yet.</p>}
          {canEdit && <button className="icon-btn edit" title="Edit summary" onClick={() => openEdit({ key: 'summary', label: 'Product summary', multiline: true }, summary)}><PencilIcon /></button>}
        </div>
        {otherNames.length > 0 && <div className="t-meta" style={{ marginTop: 8 }}><strong style={{ color: 'var(--muted)' }}>Also listed in trials as:</strong> {otherNames.join(' · ')}</div>}
      </div>
      <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <button className="btn" onClick={() => document.getElementById('drug-trials')?.scrollIntoView({ behavior: 'smooth' })}>View trials</button>
        <button className="btn" onClick={() => downloadCsv(trials, drugNames, `${drug.id}_trials.csv`)}><DownloadIcon /> Export trials</button>
      </div>
    </section>

    <section className="metrics">
      <Metric label="Trials" value={String(trials.length)} sub={[...new Set(trials.map(t => t.registry))].join(' · ')} />
      <Metric label="Development stage" value={stage.index === 3 ? 'Approved' : stage.label.replace('Phase not stated', '—')} sub={stage.fromTrials ? 'Highest phase in tracked trials' : approvals.text || 'From researched / edited status'} />
      <Metric label="Sponsors" value={String(sponsorCount)} sub={`${industry} industry-sponsored trial${industry === 1 ? '' : 's'}`} />
      <Metric label="Recruiting" value={String(recruiting)} sub={`${active} active (recruiting, upcoming or ongoing)`} />
    </section>

    {/* ---------- Field grid ---------- */}
    <section className="card pad">
      <Section title="Drug profile" aside={<span className="t-meta" style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <span>{filled} of {FIELDS.length} fields filled</span>
        <span className="origin research">Researched</span><span className="origin auto">Automatic</span><span className="origin edited">Edited</span>
        {ed.configured && <button className="linklike" onClick={() => setShowHistory(true)}>Edit history ({edits.length})</button>}
      </span>}>
        {(['identity', 'science', 'regulatory', 'evidence'] as const).map(group => <div key={group} className="fgroup">
          <div className="label-h">{{ identity: 'Identity', science: 'Pharmacology', regulatory: 'Development & regulatory', evidence: 'Clinical signals' }[group]}</div>
          <div className={`fgrid ${group === 'evidence' || group === 'regulatory' ? 'wide' : ''}`}>
            {FIELDS.filter(f => f.group === group).map(f => <FieldCell key={f.key} def={f} r={field(f.key)} canEdit={canEdit} onEdit={() => openEdit(f, field(f.key).value ?? (f.list ? [] : ''))} />)}
          </div>
        </div>)}
        {drug.auto?._links?.chembl && <div className="t-meta" style={{ marginTop: 10 }}>Automatic pharmacology from <a href={drug.auto._links.chembl} target="_blank" rel="noreferrer">ChEMBL <ExternalIcon /></a>, US FDA label and Drugs@FDA; refreshed monthly.</div>}
        {!ed.configured && <div className="t-meta" style={{ marginTop: 6 }}>Researched values are kept in <code>backend/data/drug_research.json</code>. On-site editing turns on once the site owner connects Supabase.</div>}
      </Section>
    </section>

    {/* ---------- Milestones ---------- */}
    <section className="card pad" style={{ marginTop: 16 }}>
      <Section title="Milestones" aside={<span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <div className="segmented">{(['all', 'upcoming', 'past'] as const).map(k => <button key={k} className={msFilter === k ? 'on' : ''} onClick={() => setMsFilter(k)}>{{ all: 'All', upcoming: `Upcoming (${milestones.filter(m => m.upcoming).length})`, past: 'Past' }[k]}</button>)}</div>
        {canEdit && <button className="btn" onClick={() => setAdding('milestone')}>+ Add milestone</button>}
      </span>}>
        <MilestoneList rows={milestones.filter(m => msFilter === 'all' || (msFilter === 'upcoming' ? m.upcoming : !m.upcoming))} canEdit={canEdit} onHide={hideRow} />
      </Section>
    </section>

    {/* ---------- Company news & what is coming (news agent + registry dates) ---------- */}
    {(drugNews.items.length > 0 || drugNews.upcoming.length > 0) && <div className="grid2" style={{ marginTop: 16 }} id="drug-news">
      <section className="card pad">
        <Section title={`Company news${drugNews.items.length ? ` (${drugNews.items.length})` : ''}`}>
          {drugNews.items.length ? <NewsList items={drugNews.items} drugsById={drugsById} drugId={drug.id} limit={5} />
            : <div className="note">No company press release naming {drug.name} has been found yet. The news agent reads the sponsors’ press and investor pages every night.</div>}
        </Section>
      </section>
      <section className="card pad">
        <Section title="Coming up"><UpcomingList rows={drugNews.upcoming} showTrial limit={8} /></Section>
        <p className="t-meta" style={{ marginBottom: 0 }}>Dates said by companies in their news, and estimated completion dates of running trials from the registries.</p>
      </section>
    </div>}

    {/* ---------- Efficacy & safety ---------- */}
    <div className="grid2" style={{ marginTop: 16 }}>
      {(['efficacy', 'safety'] as const).map(kind => <section key={kind} className="card pad span2">
        <Section title={kind === 'efficacy' ? 'Efficacy results' : 'Safety results'} aside={canEdit ? <button className="btn" onClick={() => setAdding('result')}>+ Add result</button> : undefined}>
          <ResultTable rows={results.filter(r => r.kind === kind)} canEdit={canEdit} onHide={hideRow} />
        </Section>
      </section>)}
    </div>

    <TrialsSection drug={drug} trials={trials} drugsById={drugsById} />

    {/* ---------- FDA label ---------- */}
    <section className="card pad" style={{ marginTop: 16 }}>
      <Section title="FDA label information" aside={fda?.set_id ? <a href={`https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=${fda.set_id}`} target="_blank" rel="noreferrer" className="t-meta">Full label on DailyMed <ExternalIcon /></a> : undefined}>
        {fda ? <>
          <Facts items={[
            ['Pharmacologic class', fda.pharm_class_epc.join(', ') || '—'],
            ['Mechanism', fda.pharm_class_moa.join(', ') || '—'],
            ['Route', fda.route.join(', ') || '—'],
            ['US brand names', fda.brand_names.join(', ') || '—'],
            ['Labelled by', fda.manufacturers.slice(0, 5).join(', ') + (fda.manufacturers.length > 5 ? ` +${fda.manufacturers.length - 5}` : '') || '—'],
            ['RxNorm ID', fda.rxcui ? <a href={`https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=${fda.rxcui}`} target="_blank" rel="noreferrer">{fda.rxcui}</a> : '—'],
          ]} />
          {fda.boxed_warning && <div className="warnbox"><strong>Boxed warning.</strong> {fda.boxed_warning}</div>}
          {fda.indications && <div style={{ marginTop: 16 }}><div className="label-h">Approved uses (US label)</div><p className={`prose ${showFullLabel ? '' : 'clamp'}`}>{fda.indications}</p></div>}
          {fda.mechanism && <div style={{ marginTop: 12 }}><div className="label-h">How it works</div><p className={`prose ${showFullLabel ? '' : 'clamp'}`}>{fda.mechanism}</p></div>}
          {(fda.indications.length > 300 || fda.mechanism.length > 300) && <button className="btn ghost" style={{ paddingLeft: 0 }} onClick={() => setShowFullLabel(v => !v)}>{showFullLabel ? 'Show less' : 'Read more'}</button>}
          <div className="t-meta" style={{ marginTop: 8 }}>The US label lists FDA-approved uses. Use in fertility treatment may be off-label.</div>
        </> : <div className="note">No US FDA drug label was found for this drug. It may be approved only outside the US (for example in Europe or China), sold as a supplement, investigational, or not a single named product.</div>}
      </Section>
    </section>

    {editing && <EditFieldModal drugId={drug.id} field={editing.field} label={editing.label} current={editing.current} multiline={editing.multiline} onClose={() => setEditing(null)} />}
    {adding && <AddItemModal drugId={drug.id} kind={adding} onClose={() => setAdding(null)} />}
    {showHistory && <Modal title={`Edit history · ${drug.name}`} onClose={() => setShowHistory(false)} wide><HistoryList edits={edits} labels={FIELD_LABELS} /></Modal>}
  </>;
}

function FieldCell({ def, r, canEdit, onEdit }: { def: FieldDef; r: ReturnType<typeof resolveField>; canEdit: boolean; onEdit: () => void }) {
  return <div className={`fcell ${r.origin === 'none' ? 'blank' : ''}`}>
    <div className="fhead">
      <span className="flabel">{def.label}</span>
      {r.origin !== 'none' && <span className={`origin ${r.origin}`}>{ORIGIN_TEXT[r.origin]}</span>}
      {canEdit && <button className="icon-btn edit" title={`Edit ${def.label}`} onClick={onEdit}><PencilIcon /></button>}
    </div>
    <div className="fvalue">{r.origin === 'none' ? <span className="t-meta">Not researched yet</span> : <FieldValue value={r.value} />}</div>
    <Sources refs={r.sources} text={r.sourceText} />
  </div>;
}

function SourceLink({ s }: { s?: SourceRef | null }) {
  if (!s || (!s.url && !s.label)) return <span className="t-meta">—</span>;
  return s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="t-meta">{s.label || 'Source'} <ExternalIcon /></a> : <span className="t-meta">{s.label}</span>;
}

function MilestoneList({ rows, canEdit, onHide }: { rows: MilestoneRow[]; canEdit: boolean; onHide: (key: string, added?: { id: number }) => void }) {
  if (!rows.length) return <div className="note">No milestones in this view. Regulatory approvals, trial readouts and launches appear here with their source.</div>;
  return <ol className="mtimeline">
    {rows.map(m => <li key={m.key} className={m.upcoming ? 'upcoming' : ''}>
      <div className="m-when">{m.label || fmtDate(m.date)}</div>
      <div className="m-body">
        <div className="m-title">{m.title}</div>
        <div className="m-meta">
          <span className="tag plain">{m.type}</span>{m.region && <span className="tag plain">{m.region}</span>}
          {m.upcoming && <span className="pill blue">Expected</span>}
          {m.added && <span className="origin edited" title={`Added by ${m.added.editor}`}>Added</span>}
          <SourceLink s={m.source} />
          {canEdit && <button className="linklike danger" onClick={() => onHide(m.key, m.added)}>Hide</button>}
        </div>
        {m.detail && <div className="t-meta">{m.detail}</div>}
      </div>
    </li>)}
  </ol>;
}

function ResultTable({ rows, canEdit, onHide }: { rows: ResultEntry[]; canEdit: boolean; onHide: (key: string, added?: { id: number }) => void }) {
  if (!rows.length) return <div className="note">No results recorded yet.</div>;
  return <div style={{ overflowX: 'auto' }}><table className="mini results">
    <thead><tr><th>Trial</th><th>Population</th><th className="hide-md">Dose · duration</th><th>Endpoint</th><th>Result</th><th>Comparator</th><th>Source</th>{canEdit && <th />}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.key}>
      <td><strong>{r.trial}</strong>{r.phase && <div className="t-meta">{r.phase}</div>}{r.added && <span className="origin edited">Added</span>}</td>
      <td>{r.population || '—'}</td>
      <td className="hide-md">{[r.dose, r.duration].filter(Boolean).join(' · ') || '—'}</td>
      <td>{r.endpoint}</td>
      <td><strong>{r.result}</strong></td>
      <td>{r.comparator || '—'}</td>
      <td><SourceLink s={r.source} /></td>
      {canEdit && <td><button className="linklike danger" onClick={() => onHide(r.key, r.added)}>Hide</button></td>}
    </tr>)}</tbody>
  </table></div>;
}

/* ============================== Trials ============================== */
function TrialsSection({ drug, trials, drugsById }: { drug: Drug; trials: Trial[]; drugsById: Map<string, Drug> }) {
  const router = useRouter();
  const [query, setQuery] = usePersistentState(`drug.${drug.id}.query`, '');
  const [status, setStatus] = usePersistentState(`drug.${drug.id}.status`, '');
  const [sponsorType, setSponsorType] = usePersistentState(`drug.${drug.id}.sponsorType`, '');
  const [continent, setContinent] = usePersistentState(`drug.${drug.id}.continent`, '');
  const [sponsor, setSponsor] = usePersistentState(`drug.${drug.id}.sponsor`, '');
  const [sort, setSort] = usePersistentState<'newest' | 'oldest' | 'largest' | 'phase'>(`drug.${drug.id}.sort`, 'newest');
  const [grouped, setGrouped] = usePersistentState(`drug.${drug.id}.grouped`, false);
  const [page, setPage] = usePersistentState(`drug.${drug.id}.page`, 0);
  const reset = () => setPage(0);

  const phaseCounts = countBy(trials, phaseKey);
  const phases = PHASE_ORDER.filter(p => phaseCounts.has(p)).map(p => ({ key: p, label: phaseName(p), value: phaseCounts.get(p)! }));
  const participants = trials.map(participantsOf).filter((n): n is number => n !== null);
  const totalParticipants = participants.reduce((a, b) => a + b, 0);
  const startYears = trials.map(t => Number((t.start_date || t.first_posted || '').slice(0, 4))).filter(Boolean);
  const industry = trials.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  const countries = countBy(trials, t => t.country_names);
  const statuses = ranked(countBy(trials, t => humanize(t.status) || 'Unknown'));
  const sponsors = ranked(countBy(trials, t => t.sponsor)).map(d => ({ ...d, onClick: () => { setSponsor(d.label); reset(); document.getElementById('drug-trials')?.scrollIntoView({ behavior: 'smooth' }); } }));
  const conditions = ranked(countBy(trials, t => [...new Set(t.conditions)]));
  const continents = ranked(countBy(trials, continentsOf));
  const years = new Map<number, number>();
  trials.forEach(t => { const y = Number((t.first_posted || '').slice(0, 4)); if (y) years.set(y, (years.get(y) || 0) + 1); });
  const combined = ranked(countBy(trials, t => (t.drug_ids || []).filter(id => id !== drug.id && drugsById.has(id))))
    .map(d => ({ label: drugsById.get(d.label)!.name, value: d.value, href: drugHref(d.label) }));
  const groupOf = (t: Trial) => sponsorGroup(t.sponsor_type);

  const filtered = trials.filter(t => (!status || (status === '_active' ? isActive(t) : t.status === status))
    && (!sponsorType || groupOf(t) === sponsorType) && (!continent || continentsOf(t).includes(continent)) && (!sponsor || t.sponsor === sponsor)
    && (!query || `${t.registry_id} ${t.title} ${t.sponsor} ${t.conditions.join(' ')}`.toLowerCase().includes(query.toLowerCase())));
  const phaseIdx = (t: Trial) => PHASE_ORDER.indexOf(phaseKey(t));
  filtered.sort((a, b) => sort === 'oldest' ? (a.first_posted || '').localeCompare(b.first_posted || '')
    : sort === 'largest' ? (participantsOf(b) || 0) - (participantsOf(a) || 0)
      : sort === 'phase' ? phaseIdx(a) - phaseIdx(b) || (b.first_posted || '').localeCompare(a.first_posted || '')
        : (b.first_posted || '').localeCompare(a.first_posted || ''));
  if (grouped) filtered.sort((a, b) => phaseIdx(a) - phaseIdx(b));
  const pageRows = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  useEffect(() => { if (page > 0 && page * PAGE_SIZE >= filtered.length) setPage(0); }, [page, filtered.length, setPage]);
  const total = trials.length || 1;

  let lastGroup = '';
  const rows: ReactNode[] = [];
  for (const t of pageRows) {
    const g = phaseName(phaseKey(t));
    if (grouped && g !== lastGroup) { rows.push(<tr key={`g-${g}`} className="group-row"><td colSpan={5}>{g} · {phaseCounts.get(phaseKey(t)) || 0} trials</td></tr>); lastGroup = g; }
    const n = participantsOf(t);
    rows.push(<tr key={t.registry_id} onClick={() => router.push(trialHref(t.registry_id))}>
      <td style={{ minWidth: 260 }}><Link href={trialHref(t.registry_id)} className="t-title rowlink" onClick={e => e.stopPropagation()}>{t.title}</Link><div className="t-meta"><RegistryIds trial={t} compact /> · {t.conditions.slice(0, 2).join(', ')}</div></td>
      <td className="hide-sm" style={{ minWidth: 160 }}><div>{t.sponsor}</div><div className="t-meta">{groupOf(t) === 'industry' ? <span className="tag">Industry</span> : sponsorTypeLabel(t.sponsor_type)}</div></td>
      <td className="hide-md nowrap">{phaseLabel(t.phase)}{n ? <div className="t-meta">{n.toLocaleString()} participants</div> : null}</td>
      <td><StatusPill status={t.status} /></td>
      <td className="hide-md nowrap">{fmtDate(t.first_posted)}</td>
    </tr>);
  }

  return <>
    <section className="card pad" style={{ marginTop: 16 }}>
      <Section title="Trials by phase" aside={<span className="t-meta">{trials.length} unique trials</span>}>
        <div className="phasebar" role="img" aria-label={phases.map(p => `${p.label}: ${p.value}`).join(', ')}>
          {phases.map((p, i) => <div key={p.key} className={`ph ph${Math.min(i, 7)}`} style={{ flexGrow: p.value }} title={`${p.label}: ${p.value} trials (${Math.round((p.value / total) * 100)}%)`} />)}
        </div>
        <div className="phase-legend">{phases.map((p, i) => <span key={p.key}><i className={`ph ph${Math.min(i, 7)}`} />{p.label} <strong>{p.value}</strong></span>)}</div>
        <div className="statrow">
          <div><div className="k">Recruiting / active</div><div className="v">{trials.filter(isRecruiting).length} / {trials.filter(isActive).length}</div></div>
          <div><div className="k">Industry-sponsored</div><div className="v">{industry} <span className="t-meta">({Math.round((industry / total) * 100)}%)</span></div></div>
          <div><div className="k">Participants (planned or enrolled)</div><div className="v">{totalParticipants ? totalParticipants.toLocaleString() : '—'}</div><div className="t-meta">{participants.length} of {trials.length} trials report a number</div></div>
          <div><div className="k">Start years</div><div className="v">{startYears.length ? `${Math.min(...startYears)}–${Math.max(...startYears)}` : '—'}</div></div>
        </div>
      </Section>
    </section>

    <div className="grid2" style={{ marginTop: 16 }}>
      <section className="card pad"><Section title="Trial status"><BarList data={statuses} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Region"><BarList data={continents.map(c => ({ ...c, onClick: () => { setContinent(c.label); reset(); document.getElementById('drug-trials')?.scrollIntoView({ behavior: 'smooth' }); } }))} total={trials.length} /></Section></section>
      <section className="card pad span2"><Section title="Trials over time"><YearColumns counts={years} from={2015} to={new Date().getFullYear()} /></Section></section>
      <section className="card pad"><Section title="Top sponsors"><BarList data={sponsors} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Conditions studied"><BarList data={conditions} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Countries"><BarList data={ranked(countries)} total={trials.length} /></Section></section>
      <section className="card pad"><Section title="Often studied with">{combined.length ? <BarList data={combined} unit="shared trials" /> : <div className="note">Not combined with other profiled drugs in these trials.</div>}</Section></section>
    </div>

    <section className="card" id="drug-trials" style={{ marginTop: 16 }}>
      <div className="toolbar">
        <strong style={{ marginRight: 8 }}>Trials with {drug.name}</strong>
        <label className="search"><SearchIcon /><input className="field" placeholder="Search these trials" value={query} onChange={e => { setQuery(e.target.value); reset(); }} /></label>
        <select className="field" value={sponsorType} onChange={e => { setSponsorType(e.target.value); reset(); }} aria-label="Sponsor type">
          <option value="">All sponsors</option><option value="industry">Industry</option><option value="academic">Academic / hospital</option><option value="government">Government</option>
        </select>
        <select className="field" value={status} onChange={e => { setStatus(e.target.value); reset(); }} aria-label="Status">
          <option value="">Any status</option><option value="_active">Active (any)</option>{[...new Set(trials.map(t => t.status))].sort().map(s => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
        <select className="field" value={continent} onChange={e => { setContinent(e.target.value); reset(); }} aria-label="Region">
          <option value="">All regions</option>{[...CONTINENT_NAMES, 'Other'].filter(c => continents.some(x => x.label === c)).map(c => <option key={c}>{c}</option>)}
        </select>
        <select className="field" value={sort} onChange={e => setSort(e.target.value as typeof sort)} aria-label="Sort">
          <option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="largest">Most participants</option><option value="phase">Earliest phase</option>
        </select>
        <label className="check"><input type="checkbox" checked={grouped} onChange={e => setGrouped(e.target.checked)} /> Group by phase</label>
        {sponsor && <button className="btn" onClick={() => setSponsor('')}>Sponsor: {sponsor} ✕</button>}
      </div>
      <div className="resultline"><span>{filtered.length} of {trials.length} trials
        {(query || status || sponsorType || continent || sponsor) && <button className="btn ghost" style={{ height: 26, marginLeft: 6 }} onClick={() => { setQuery(''); setStatus(''); setSponsorType(''); setContinent(''); setSponsor(''); setPage(0); }}>Clear filters</button>}</span></div>
      <div style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead><tr><th>Trial</th><th className="hide-sm">Sponsor</th><th className="hide-md">Phase</th><th>Status</th><th className="hide-md">First posted</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
        {!pageRows.length && <div className="empty"><strong>No trials match</strong>Change the filters.</div>}
      </div>
      <Pager page={page} total={filtered.length} onChange={setPage} />
    </section>
  </>;
}
