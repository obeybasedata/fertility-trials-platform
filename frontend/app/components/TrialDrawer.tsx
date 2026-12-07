'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import type { Drug, Trial } from '../lib/data';
import { arr, cleanText, computeDiff, drugHref, fmtDate, fmtIST, humanize, obj, path, phaseLabel, sponsorGroup, sponsorTypeLabel, str, useHistory } from '../lib/data';
import { CloseIcon, Criteria, ExternalIcon, Facts, Section, StatusPill } from './ui';

export type DrawerTab = 'overview' | 'design' | 'eligibility' | 'outcomes' | 'locations' | 'history';

export function DrugChips({ ids, drugsById, stop = false, onNavigate }: { ids: string[]; drugsById: Map<string, Drug>; stop?: boolean; onNavigate?: () => void }) {
  const shown = ids.filter(id => drugsById.has(id));
  if (!shown.length) return null;
  return <span className="drug-chips">{shown.map(id => <Link key={id} href={drugHref(id)} className="drug-chip" onClick={e => { if (stop) e.stopPropagation(); onNavigate?.(); }} title={`Open the ${drugsById.get(id)!.name} drug profile`}>{drugsById.get(id)!.name}</Link>)}</span>;
}

export function TrialDrawer({ trial, drugsById, tab, onTab, onClose }: { trial: Trial; drugsById: Map<string, Drug>; tab: DrawerTab; onTab: (t: DrawerTab) => void; onClose: () => void }) {
  const p = obj(trial.raw.protocolSection);
  const ident = obj(p.identificationModule);
  const statusM = obj(p.statusModule);
  const design = obj(p.designModule);
  const desc = obj(p.descriptionModule);
  const sponsorM = obj(p.sponsorCollaboratorsModule);
  const elig = obj(p.eligibilityModule);
  const outcomes = obj(p.outcomesModule);
  const contacts = obj(p.contactsLocationsModule);
  const armsM = obj(p.armsInterventionsModule);
  const locations = arr(contacts.locations).map(obj);
  const [showAllLocations, setShowAllLocations] = useState(false);
  const allHistory = useHistory(tab === 'history');
  const history = (allHistory || []).filter(h => h.registry_id === trial.registry_id);
  const drugIds = trial.drug_ids || [];

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const tabs: Array<[DrawerTab, string]> = [
    ['overview', 'Overview'], ['design', 'Drugs & design'], ['eligibility', 'Eligibility'],
    ['outcomes', 'Outcomes'], ['locations', `Locations${locations.length ? ` (${locations.length})` : ''}`], ['history', 'Change history'],
  ];
  const dateWithType = (s: unknown) => { const o = obj(s); const d = fmtDate(str(o.date)); return d === '—' ? '—' : `${d}${str(o.type) === 'ESTIMATED' ? ' (est.)' : ''}`; };
  const enrollment = obj(design.enrollmentInfo);
  // Map each listed intervention to the drug profiles it matched.
  const interventionDrugs = new Map<string, string[]>();
  trial.interventions.forEach((it, i) => interventionDrugs.set(str(it.name), (trial.intervention_drug_ids || [])[i] || []));

  return <>
    <div className="scrim" onClick={onClose} />
    <aside className="drawer" role="dialog" aria-modal="true" aria-label={trial.title}>
      <div className="d-head">
        <div className="d-top">
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <span className="mono" style={{ color: 'var(--muted)' }}>{trial.registry_id}</span>
            <StatusPill status={trial.status} />
            {sponsorGroup(trial.sponsor_type) === 'industry' && <span className="tag">Industry</span>}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <a className="btn" href={trial.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none', color: 'var(--text)' }}>ClinicalTrials.gov <ExternalIcon /></a>
            <button className="icon-btn" onClick={onClose} aria-label="Close"><CloseIcon /></button>
          </div>
        </div>
        <h2>{trial.title}</h2>
        <div className="sponsor">{trial.sponsor} · {phaseLabel(trial.phase)} · {humanize(trial.study_type)}</div>
        <nav className="d-tabs">{tabs.map(([key, label]) => <button key={key} className={`tab ${tab === key ? 'active' : ''}`} onClick={() => onTab(key)}>{label}</button>)}</nav>
      </div>

      <div className="d-body">
        {tab === 'overview' && <>
          {drugIds.length > 0 && <Section title="Drugs studied"><DrugChips ids={drugIds} drugsById={drugsById} onNavigate={onClose} /><div className="t-meta" style={{ marginTop: 6 }}>Click a drug to open its profile.</div></Section>}
          {str(desc.briefSummary) && <Section title="Summary"><p className="prose">{cleanText(str(desc.briefSummary))}</p></Section>}
          <Section title="Key facts">
            <Facts items={[
              ['Sponsor', trial.sponsor], ['Sponsor type', sponsorTypeLabel(trial.sponsor_type)],
              ['Phase', phaseLabel(trial.phase)], ['Study type', humanize(trial.study_type)],
              ['Enrolment', enrollment.count ? `${enrollment.count} participants${str(enrollment.type) === 'ESTIMATED' ? ' (est.)' : ''}` : '—'],
              ['Countries', trial.country_names.join(', ') || '—'],
              ['Start', dateWithType(statusM.startDateStruct)], ['Primary completion', dateWithType(statusM.primaryCompletionDateStruct)],
              ['Completion', dateWithType(statusM.completionDateStruct)], ['First posted', fmtDate(trial.first_posted)],
              ['Last updated', fmtDate(trial.last_updated)], ['Official title', str(ident.officialTitle) || '—'],
              ['Other IDs', arr(ident.secondaryIdInfos).map(x => str(obj(x).id)).filter(Boolean).join(', ') || str(obj(ident.orgStudyIdInfo).id) || '—'],
              ['Collaborators', arr(sponsorM.collaborators).map(x => str(obj(x).name)).join(', ') || '—'],
              ['Why stopped', str(statusM.whyStopped) || '—'],
            ]} />
          </Section>
          <Section title="Conditions"><div className="chips">{trial.conditions.map(c => <span key={c} className="chip">{c}</span>)}</div></Section>
          {arr(obj(p.conditionsModule).keywords).length > 0 && <Section title="Keywords"><div className="chips">{arr(obj(p.conditionsModule).keywords).map(k => <span key={str(k)} className="chip">{str(k)}</span>)}</div></Section>}
          {str(desc.detailedDescription) && <Section title="Detailed description"><p className="prose">{cleanText(str(desc.detailedDescription))}</p></Section>}
        </>}

        {tab === 'design' && <>
          <Section title="Interventions">
            {arr(armsM.interventions).map((raw, i) => { const it = obj(raw); const ids = interventionDrugs.get(str(it.name)) || []; return <div className="box" key={i}>
              <div className="box-title">{str(it.name)} <span className="tag plain">{humanize(str(it.type))}</span></div>
              {arr(it.otherNames).length > 0 && <div className="t-meta">Also known as: {arr(it.otherNames).map(str).join(', ')}</div>}
              {str(it.description) && <p>{cleanText(str(it.description))}</p>}
              {ids.length > 0 && <div style={{ marginTop: 8 }}><span className="t-meta" style={{ marginRight: 6 }}>Drug profile:</span><DrugChips ids={ids} drugsById={drugsById} onNavigate={onClose} /></div>}
            </div>; })}
          </Section>
          {arr(armsM.armGroups).length > 0 && <Section title="Study arms">
            {arr(armsM.armGroups).map((raw, i) => { const g = obj(raw); return <div className="box" key={i}>
              <div className="box-title">{str(g.label)} {str(g.type) && <span className="tag plain">{humanize(str(g.type))}</span>}</div>
              {str(g.description) && <p>{cleanText(str(g.description))}</p>}
              {arr(g.interventionNames).length > 0 && <div className="t-meta">Receives: {arr(g.interventionNames).map(str).join(', ')}</div>}
            </div>; })}
          </Section>}
          <Section title="Study design">
            <Facts items={[
              ['Allocation', humanize(str(path(design, 'designInfo.allocation'))) || '—'],
              ['Intervention model', humanize(str(path(design, 'designInfo.interventionModel'))) || '—'],
              ['Primary purpose', humanize(str(path(design, 'designInfo.primaryPurpose'))) || '—'],
              ['Masking', humanize(str(path(design, 'designInfo.maskingInfo.masking'))) || '—'],
              ['Who is masked', arr(path(design, 'designInfo.maskingInfo.whoMasked')).map(x => humanize(str(x))).join(', ') || '—'],
              ['Model description', str(path(design, 'designInfo.interventionModelDescription')) || '—'],
            ]} />
          </Section>
        </>}

        {tab === 'eligibility' && <>
          <Section title="Who can take part">
            <Facts items={[
              ['Sex', humanize(str(elig.sex)) || '—'], ['Age', [str(elig.minimumAge), str(elig.maximumAge)].filter(Boolean).join(' – ') || '—'],
              ['Healthy volunteers', elig.healthyVolunteers === undefined ? '—' : elig.healthyVolunteers ? 'Accepted' : 'Not accepted'],
              ['Age groups', arr(elig.stdAges).map(x => humanize(str(x))).join(', ') || '—'],
            ]} />
          </Section>
          {str(elig.eligibilityCriteria) ? <Section title="Criteria"><Criteria text={str(elig.eligibilityCriteria)} /></Section> : <div className="note">No eligibility criteria listed.</div>}
        </>}

        {tab === 'outcomes' && <>
          {(['primaryOutcomes', 'secondaryOutcomes', 'otherOutcomes'] as const).map(key => arr(outcomes[key]).length > 0 && <Section key={key} title={key === 'primaryOutcomes' ? 'Primary outcomes' : key === 'secondaryOutcomes' ? 'Secondary outcomes' : 'Other outcomes'}>
            {arr(outcomes[key]).map((raw, i) => { const o = obj(raw); return <div className="outcome" key={i}>
              <div className="m">{cleanText(str(o.measure))}</div>
              {str(o.description) && <p style={{ color: '#4b5563', margin: '4px 0 0', fontSize: 13.5 }}>{cleanText(str(o.description))}</p>}
              {str(o.timeFrame) && <div className="tf">Time frame: {str(o.timeFrame)}</div>}
            </div>; })}
          </Section>)}
          {!arr(outcomes.primaryOutcomes).length && !arr(outcomes.secondaryOutcomes).length && <div className="note">No outcome measures listed.</div>}
          {Boolean(trial.raw.hasResults) && <div className="note">Results have been posted for this trial. <a href={`${trial.source_url}?tab=results`} target="_blank" rel="noreferrer">View results on ClinicalTrials.gov</a></div>}
        </>}

        {tab === 'locations' && <>
          {arr(contacts.centralContacts).length > 0 && <Section title="Contacts">
            {arr(contacts.centralContacts).map((raw, i) => { const c = obj(raw); return <div className="box" key={i}><div className="box-title">{str(c.name) || 'Study contact'}</div><div className="t-meta">{[str(c.phone), str(c.email)].filter(Boolean).join(' · ')}</div></div>; })}
          </Section>}
          {arr(contacts.overallOfficials).length > 0 && <Section title="Investigators">
            {arr(contacts.overallOfficials).map((raw, i) => { const c = obj(raw); return <div key={i} style={{ marginBottom: 6 }}><strong>{str(c.name)}</strong> <span className="t-meta">· {humanize(str(c.role))}{str(c.affiliation) ? ` · ${str(c.affiliation)}` : ''}</span></div>; })}
          </Section>}
          <Section title="Sites">
            {locations.length ? <>
              <table className="mini"><thead><tr><th>Facility</th><th>City</th><th>Country</th></tr></thead>
                <tbody>{(showAllLocations ? locations : locations.slice(0, 25)).map((l, i) => <tr key={i}><td>{str(l.facility) || '—'}</td><td>{[str(l.city), str(l.state)].filter(Boolean).join(', ') || '—'}</td><td>{str(l.country) || '—'}</td></tr>)}</tbody>
              </table>
              {locations.length > 25 && !showAllLocations && <button className="btn" style={{ marginTop: 10 }} onClick={() => setShowAllLocations(true)}>Show all {locations.length} sites</button>}
            </> : <div className="note">No study sites listed.</div>}
          </Section>
        </>}

        {tab === 'history' && <>
          {allHistory === null && <div className="note">Loading history…</div>}
          {allHistory !== null && history.length === 0 && <div className="note">No history recorded for this trial yet.</div>}
          {[...history].sort((a, b) => b.id - a.id).map(h => {
            const diff = computeDiff(h.previous, h.current);
            return <div className="timeline-item" key={h.id}>
              <div style={{ fontWeight: 600 }}>{h.change_type === 'updated' ? `${diff.length} field${diff.length === 1 ? '' : 's'} changed` : 'Added to tracker'}</div>
              <div className="t-meta" style={{ marginBottom: 10 }}>Detected {fmtIST(h.detected_at)} IST{h.source_last_updated ? ` · registry updated ${fmtDate(h.source_last_updated)}` : ''}</div>
              {h.change_type === 'updated' && diff.length > 0 && <table className="mini">
                <thead><tr><th style={{ width: '30%' }}>Field</th><th>Before</th><th>After</th></tr></thead>
                <tbody>{diff.map((d, i) => <tr key={i}><td style={{ fontWeight: 550 }}>{d.label}</td><td><span className="diff-old">{d.before}</span></td><td><span className="diff-new">{d.after}</span></td></tr>)}</tbody>
              </table>}
              {h.change_type !== 'updated' && <div className="note">This is the first version saved. Future edits by the sponsor will appear here as before/after changes.</div>}
            </div>;
          })}
        </>}
      </div>
    </aside>
  </>;
}
