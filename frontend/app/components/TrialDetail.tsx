'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import type { Drug, Trial } from '../lib/data';
import { NATIONAL_REGISTRIES, arr, loadJson, cleanText, companyHref, diffOf, drugHref, registrationsOf, fmtDate, fmtIST, humanize, obj, path, newsForTrial, decksForTrial, phaseLabel, sponsorGroup, sponsorTypeLabel, str, useHistory, useNews } from '../lib/data';
import { ChangeDetails, changeSummary } from './ChangeLog';
import { FollowButton } from './Editing';
import { DeckList, NewsList, UpcomingList } from './News';
import { MentionSource, tidyMention } from './Programmes';
import { Criteria, ExternalIcon, Facts, StatusPill } from './ui';
import { TrialSitesBlock } from './SitesMap';
import { describeTrial } from '../lib/descfacts';

export function trialHref(id: string, section?: string): string {
  if (section === 'history') return trialHistoryHref(id);
  return `/trial/?id=${encodeURIComponent(id)}${section ? `#${section}` : ''}`;
}

/** The change history of a trial has its own page (it loads the large history file). */
export function trialHistoryHref(id: string): string {
  return `/trial/history/?id=${encodeURIComponent(id)}`;
}

export function DrugChips({ ids, drugsById, stop = false, max }: { ids: string[]; drugsById: Map<string, Drug>; stop?: boolean; max?: number }) {
  const all = ids.filter(id => drugsById.has(id));
  if (!all.length) return null;
  const shown = max && all.length > max ? all.slice(0, max - 1) : all;
  const rest = all.length - shown.length;
  return <span className="drug-chips">{shown.map(id => <Link key={id} href={drugHref(id)} className="drug-chip" onClick={e => stop && e.stopPropagation()} title={`Open the ${drugsById.get(id)!.name} drug profile`}>{drugsById.get(id)!.name}</Link>)}{rest > 0 && <span className="drug-chip more" title={all.slice(shown.length).map(id => drugsById.get(id)!.name).join(', ')}>+{rest} more</span>}</span>;
}

function Block({ id, title, count, children }: { id: string; title: string; count?: number; children: ReactNode }) {
  return <section id={id} className="card pad block" data-section>
    <h2 className="block-title">{title}{count !== undefined && <span className="count">{count}</span>}</h2>
    {children}
  </section>;
}

function Sub({ title, children }: { title: string; children: ReactNode }) {
  return <div className="section"><h3>{title}</h3>{children}</div>;
}

export function TrialDetail({ trial, drugsById, titles }: { trial: Trial; drugsById: Map<string, Drug>; titles?: Map<string, string> }) {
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
  // The Drugs section lists the medicines only; how and to whom they are given is under Arms & design.
  const DRUG_TYPES = new Set(['DRUG', 'BIOLOGICAL', 'COMBINATION_PRODUCT', 'DIETARY_SUPPLEMENT', 'GENETIC']);
  const drugItems = arr(armsM.interventions).map((raw, i) => ({ it: obj(raw), ids: (trial.intervention_drug_ids || [])[i] || [] }))
    .filter(({ it, ids }) => ids.length > 0 || DRUG_TYPES.has(str(it.type).toUpperCase()))
    .filter(({ it }, k, all) => all.findIndex(x => str(x.it.name).toLowerCase() === str(it.name).toLowerCase()) === k);
  const refs = obj(p.referencesModule);
  const oversight = obj(p.oversightModule);
  const locations = arr(contacts.locations).map(obj);
  const references = arr(refs.references).map(obj);
  const links = arr(refs.seeAlsoLinks).map(obj);
  const enrollment = obj(design.enrollmentInfo);
  const drugIds = trial.drug_ids || [];
  const [showAllLocations, setShowAllLocations] = useState(false);
  const news = useNews();
  const trialNews = newsForTrial(news, trial);
  const trialDecks = decksForTrial(news, trial);
  const trialIdSet = new Set([trial.registry_id, ...(trial.registrations || []).map(r => r.id)]);
  // What companies said about this trial in their releases and decks (company-reported programmes)
  const statements = (news?.programmes || []).flatMap(p => p.mentions.filter(m => m.trial_ids.some(t => trialIdSet.has(t))).map(m => ({ ...m, programme: p.name })))
    .filter((m, k, all) => all.findIndex(x => tidyMention(x.text) === tidyMention(m.text)) === k)
    .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
  const hasNews = statements.length > 0 || trialNews.direct.length + trialNews.related.length + trialNews.upcoming.length + trialDecks.length > 0;
  const [active, setActive] = useState('interventions');
  const papers = useTrialPapers(trial.group_id || trial.registry_id);
  const [showAllDesign, setShowAllDesign] = useState(false);
  const [showWhere, setShowWhere] = useState(false);
  const extraInd = trial.inclusion_indications || [];
  const [copied, setCopied] = useState(false);

  const dateWithType = (s: unknown) => { const o = obj(s); const d = fmtDate(str(o.date)); return d === '—' ? '—' : `${d}${str(o.type) === 'ESTIMATED' ? ' (est.)' : ''}`; };
  const outcomeCount = ['primaryOutcomes', 'secondaryOutcomes', 'otherOutcomes'].reduce((n, k) => n + arr(outcomes[k]).length, 0);

  const eu = trial.registry !== 'ClinicalTrials.gov';
  const national = isNational(trial.registry);
  const nat = nationalParts(trial);
  const nav: Array<[string, string, boolean]> = national ? [
    ['interventions', 'Drugs', true],
    ['sites', 'Sites', nat.sites.length > 0],
    ['results', 'Results & papers', nat.results.length > 0],
    ['record', 'Registry record', true],
    ['papers', 'Papers', Boolean(papers && papers.papers.length)],
    ['news', 'News & upcoming', hasNews],
  ] : eu ? [
    ['interventions', 'Drugs', true],
    ['endpoints', 'Endpoints', Boolean(str(obj(trial.raw.overview).primaryEndPoint))],
    ['record', 'Registry record', true],
    ['papers', 'Papers', Boolean(papers && papers.papers.length)],
    ['news', 'News & upcoming', hasNews],
  ] : [
    ['interventions', 'Drugs', true],
    ['design', 'Arms & design', true],
    ['eligibility', 'Eligibility', true],
    ['outcomes', 'Outcomes', true],
    ['sitemap', 'Sites map', true],
    ['locations', 'Locations & contacts', true],
    ['references', 'References', references.length + links.length > 0],
    ['papers', 'Papers', Boolean(papers && papers.papers.length)],
    ['news', 'News & upcoming', hasNews],
  ];

  // Highlight the section in view.
  useEffect(() => {
    const sections = [...document.querySelectorAll<HTMLElement>('[data-section]')];
    const io = new IntersectionObserver(entries => {
      const visible = entries.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
      if (visible[0]) setActive(visible[0].target.id);
    }, { rootMargin: '-80px 0px -60% 0px' });
    sections.forEach(s => io.observe(s));
    if (window.location.hash) {
      const target = document.getElementById(window.location.hash.slice(1));
      if (target) setTimeout(() => target.scrollIntoView(), 50);
    }
    return () => io.disconnect();
  }, [trial.registry_id]);

  const euOv = obj(trial.raw.overview);
  const euSummary = obj(trial.raw.summary);
  const details: Array<[string, ReactNode]> = national ? [
    ['Sponsor', trial.company_id ? <Link href={companyHref(trial.company_id)}>{trial.sponsor}</Link> : trial.sponsor || '—'],
    ['Sponsor type', str(trial.raw.sponsor_class) || sponsorTypeLabel(trial.sponsor_type)],
    ['Phase', phaseLabel(trial.phase)], ['Study type', humanize(trial.study_type) || '—'],
    ['Countries', trial.country_names.join(', ') || '—'],
    ['Funders', arr(trial.raw.funders).map(str).filter(Boolean).join('; ') || '—'],
    ['Other registry IDs', arr(trial.raw.secondary_ids).map(str).filter(Boolean).join(' · ') || '—'],
  ] : eu ? [
    ['Sponsor', trial.company_id ? <Link href={companyHref(trial.company_id)}>{trial.sponsor}</Link> : trial.sponsor],
    ['Sponsor type', trial.registry === 'CTIS' ? str(euOv.sponsorType) || sponsorTypeLabel(trial.sponsor_type) : sponsorTypeLabel(trial.sponsor_type)],
    ['Phase', phaseLabel(trial.phase)],
    ['Countries', trial.country_names.join(', ') || '—'],
    ['Age group', str(euOv.ageGroup) || '—'], ['Sex', str(euOv.gender) || '—'],
    ['Sponsor protocol code', str(euSummary["sponsor's protocol code number"]) || '—'],
    ['National authority', str(euSummary['national competent authority']) || '—'],
    ['Therapeutic area', arr(euOv.therapeuticAreas).map(str).join('; ') || '—'],
  ] : [
    ['Sponsor', trial.company_id ? <Link href={companyHref(trial.company_id)}>{trial.sponsor}</Link> : trial.sponsor], ['Sponsor type', sponsorTypeLabel(trial.sponsor_type)],
    ['Collaborators', arr(sponsorM.collaborators).map(x => str(obj(x).name)).join(', ') || '—'],
    ['Responsible party', [str(path(sponsorM, 'responsibleParty.investigatorFullName')), str(path(sponsorM, 'responsibleParty.investigatorAffiliation'))].filter(Boolean).join(', ') || humanize(str(path(sponsorM, 'responsibleParty.type'))) || '—'],
    ['Phase', phaseLabel(trial.phase)], ['Study type', humanize(trial.study_type)],
    ['Countries', trial.country_names.join(', ') || '—'],
    ['Other study IDs', otherStudyIds(ident)],
    ['Status verified', fmtDate(str(statusM.statusVerifiedDate))],
    ...(str(statusM.whyStopped) ? [['Why stopped', str(statusM.whyStopped)] as [string, ReactNode]] : []),
    ['FDA-regulated drug', oversight.isFdaRegulatedDrug === undefined ? '—' : oversight.isFdaRegulatedDrug ? 'Yes' : 'No'],
    ['Data monitoring committee', oversight.oversightHasDmc === undefined ? '—' : oversight.oversightHasDmc ? 'Yes' : 'No'],
  ];
  const keywords = eu ? [] : arr(obj(p.conditionsModule).keywords).map(str);
  const summaryText = eu ? '' : cleanText(str(desc.briefSummary));
  const detailText = eu ? '' : cleanText(str(desc.detailedDescription));
  // The summary and description are not shown as such: their trial facts go to the section they belong to.
  const descFacts = describeTrial(summaryText, detailText,
    [...drugIds.map(id => drugsById.get(id)?.name || ''), ...arr(armsM.interventions).flatMap(x => [str(obj(x).name), ...arr(obj(x).otherNames).map(str)])],
    JSON.stringify([armsM.armGroups, outcomes]));

  const kpis: Array<[string, string]> = [
    ['Enrolment', national ? nat.enrolment : eu ? (str(path(trial.raw, 'overview.totalNumberEnrolled')) || '—') : enrollment.count ? `${enrollment.count}${str(enrollment.type) === 'ESTIMATED' ? ' (est.)' : ''}` : '—'],
    ['Start', eu ? fmtDate(trial.start_date) : dateWithType(statusM.startDateStruct)],
    [eu ? 'Registry status' : 'Primary completion', national ? humanize(trial.status) : eu ? (str(trial.raw.registry_status) || humanize(trial.status)) : dateWithType(statusM.primaryCompletionDateStruct)],
    ['Completion', eu ? fmtDate(trial.completion_date) : dateWithType(statusM.completionDateStruct)],
    ['First posted', fmtDate(trial.first_posted)], ['Last updated', fmtDate(trial.last_updated)],
  ];

  function copyLink() {
    navigator.clipboard?.writeText(window.location.href.split('#')[0]).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
  }

  return <>
    <section className="card trial-hero">
      <div className="hero-top">
        <div className="hero-tags">
          <span className="hero-id mono">{trial.registry_id}</span>
          <StatusPill status={trial.status} />
          {trial.status_source && <span className="tag plain" title={`Registry: ${humanize(trial.status_registry || '')}`}>From company news</span>}
          {sponsorGroup(trial.sponsor_type) === 'industry' && <span className="tag">Industry</span>}
          {(Boolean(trial.raw.hasResults) || Boolean(trial.raw.results_posted)) && <span className="tag plain">Results posted</span>}
          {arr(trial.raw.translated).length > 0 && <span className="tag plain" title="Some fields were translated automatically into English">Translated</span>}
          <span className="tag plain">{trial.registry}</span>
        </div>
        <div className="trial-actions">
          <FollowButton kind="trial" target={trial.registry_id} label={trial.title.slice(0, 140)} />
          <button className="btn" onClick={copyLink}>{copied ? 'Link copied' : 'Copy link'}</button>
          <a className="btn primary" href={trial.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none' }}>View on {trial.registry} <ExternalIcon /></a>
        </div>
      </div>
      <h1>{trial.title}</h1>
      {trial.status_source && <p className="status-note">
        <strong>Shown as {humanize(trial.status)}</strong> because {trial.status_source.company} reported the first patient{trial.status_source.date ? ` on ${fmtDate(trial.status_source.date)}` : ''}: “{trial.status_source.sentence}”{' '}
        <a href={trial.status_source.url} target="_blank" rel="noreferrer">source <ExternalIcon /></a>
        <span className="t-meta"> · {trial.registry} still says {humanize(trial.status_registry || '')}.</span>
      </p>}
      {str(ident.officialTitle) && str(ident.officialTitle) !== trial.title && <p className="official">{str(ident.officialTitle)}</p>}
      <div className="hero-meta">
        <span><em>Sponsor</em>{trial.company_id ? <Link href={companyHref(trial.company_id)}>{trial.sponsor}</Link> : trial.sponsor}</span>
        <span><em>Phase</em>{phaseLabel(trial.phase)}</span>
        <span><em>Study type</em>{humanize(trial.study_type) || '—'}</span>
        {trial.country_names.length > 0 && <span><em>Countries</em>{trial.country_names.length > 3 ? `${trial.country_names.slice(0, 3).join(', ')} +${trial.country_names.length - 3}` : trial.country_names.join(', ')}</span>}
      </div>
      {(trial.conditions.length > 0 || extraInd.length > 0) && <div className="hero-indication">
        <div className="ind-row"><span className="hero-label">Indication</span>
          <div className="chips">{trial.conditions.map(c => <span key={c} className="chip cond">{c.length > 120 ? c.slice(0, 120) + '…' : c}</span>)}
            {trial.conditions.length === 0 && <span className="t-meta">Not given by the registry</span>}</div></div>
        {extraInd.length > 0 && <div className="ind-row">
          <span className="hero-label" title="Named in the trial's inclusion criteria, not in the registry's condition field">From inclusion criteria</span>
          <div className="chips">{extraInd.map(x => <span key={x.term} className="chip cond-inc" title={`Inclusion criterion: “${x.quote}”`}>{x.term}</span>)}
            <button type="button" className="linklike ind-toggle" onClick={() => setShowWhere(v => !v)}>{showWhere ? 'Hide' : 'Show where'}</button></div>
        </div>}
        {showWhere && extraInd.length > 0 && <ul className="ind-quotes">{[...new Set(extraInd.map(x => x.quote))].map(q => <li key={q}>
          <strong>{extraInd.filter(x => x.quote === q).map(x => x.term).join(', ')}:</strong> “{q}”</li>)}</ul>}
      </div>}
      {drugIds.length > 0 && <div className="hero-drugs"><span className="hero-label">Drugs</span><DrugChips ids={drugIds} drugsById={drugsById} /></div>}
      {arr(trial.raw.translated).length > 0 && <div className="note" style={{ marginTop: 12 }}>
        Translated automatically into English from the registry’s own language ({arr(trial.raw.translated).map(str).map(f => f.replace('interventions.', 'intervention ')).join(', ')}).
        The original wording is in the registry record linked above.
      </div>}
      <Registrations trial={trial} />
      <div className="kpis">{kpis.map(([k, v]) => <div key={k} className="kpi"><div className="k">{k}</div><div className="v">{v}</div></div>)}</div>
    </section>

    <nav className="trial-tabs" aria-label="Sections">
      {nav.filter(([, , show]) => show).map(([id, label]) => <a key={id} href={`#${id}`} className={active === id ? 'on' : ''} onClick={e => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' }); window.history.replaceState(null, '', `#${id}`); }}>{label}</a>)}
      <Link href={trialHistoryHref(trial.registry_id)} className="tab-link">Change history →</Link>
    </nav>

    <div className="trial-body">
      <div className="trial-content">
        {national ? <NationalBlocks trial={trial} drugsById={drugsById} /> : eu ? <EuBlocks trial={trial} drugsById={drugsById} /> : <>
        <Block id="interventions" title="Drugs" count={drugItems.length}>
          {drugItems.length === 0 && <p className="t-meta" style={{ margin: 0 }}>No drug is named among this trial’s interventions; see Arms &amp; design.</p>}
          <div className="drug-grid">{drugItems.map(({ it, ids }, i) => <div className="drug-card" key={i}>
            <div className="box-title">{str(it.name)} <span className="tag plain">{humanize(str(it.type))}</span></div>
            {arr(it.otherNames).length > 0 && <div className="t-meta">Also known as: {arr(it.otherNames).map(str).join(', ')}</div>}
            {ids.length > 0 && <div className="drug-card-link"><DrugChips ids={ids} drugsById={drugsById} /></div>}
          </div>)}</div>
        </Block>

        <Block id="design" title="Arms & design">
          {arr(armsM.armGroups).length > 0 && <Sub title="Study arms">
            {arr(armsM.armGroups).map((raw, i) => { const g = obj(raw); return <div className="box" key={i}>
              <div className="box-title">{str(g.label)} {str(g.type) && <span className="tag plain">{humanize(str(g.type))}</span>}</div>
              {str(g.description) && <p>{cleanText(str(g.description))}</p>}
              {arr(g.interventionNames).length > 0 && <div className="t-meta">Receives: {arr(g.interventionNames).map(str).join(', ')}</div>}
            </div>; })}
          </Sub>}
          <Sub title="Study design">
            <Facts items={[
              ['Allocation', str(path(design, 'designInfo.allocation')).toUpperCase() === 'NA' ? 'Not applicable (single group)' : humanize(str(path(design, 'designInfo.allocation'))) || '—'],
              ['Intervention model', humanize(str(path(design, 'designInfo.interventionModel'))) || '—'],
              ['Primary purpose', humanize(str(path(design, 'designInfo.primaryPurpose'))) || '—'],
              ['Masking', humanize(str(path(design, 'designInfo.maskingInfo.masking'))) || '—'],
              ['Who is masked', arr(path(design, 'designInfo.maskingInfo.whoMasked')).map(x => humanize(str(x))).join(', ') || '—'],
              ['Model description', str(path(design, 'designInfo.interventionModelDescription')) || '—'],
              ['Masking description', str(path(design, 'designInfo.maskingInfo.maskingDescription')) || '—'],
            ]} />
          </Sub>
          {descFacts.design.length > 0 && <Sub title="From the study description">
            <ul className="desc-facts">{(showAllDesign ? descFacts.design : descFacts.design.slice(0, 5)).map(x => <li key={x}>{x}</li>)}</ul>
            {descFacts.design.length > 5 && <button type="button" className="linklike" onClick={() => setShowAllDesign(v => !v)}>{showAllDesign ? 'Show less' : `Show all ${descFacts.design.length}`}</button>}
          </Sub>}
        </Block>

        <Block id="eligibility" title="Eligibility">
          {descFacts.population.length > 0 && <Sub title="Who is enrolled"><ul className="desc-facts">{descFacts.population.map(x => <li key={x}>{x}</li>)}</ul></Sub>}
          <Sub title="Who can take part">
            <Facts items={[
              ['Sex', humanize(str(elig.sex)) || '—'], ['Age', [str(elig.minimumAge), str(elig.maximumAge)].filter(Boolean).join(' – ') || '—'],
              ['Healthy volunteers', elig.healthyVolunteers === undefined ? '—' : elig.healthyVolunteers ? 'Accepted' : 'Not accepted'],
              ['Age groups', arr(elig.stdAges).map(x => humanize(str(x))).join(', ') || '—'],
            ]} />
          </Sub>
          {str(elig.eligibilityCriteria) ? <Sub title="Criteria"><Criteria text={str(elig.eligibilityCriteria)} /></Sub> : <div className="note">No eligibility criteria listed.</div>}
        </Block>

        <Block id="outcomes" title="Outcomes" count={outcomeCount}>
          {descFacts.objective.length > 0 && <Sub title="Study objective">{descFacts.objective.map(x => <p key={x} className="objective">{x}</p>)}</Sub>}
          {(['primaryOutcomes', 'secondaryOutcomes', 'otherOutcomes'] as const).map(key => arr(outcomes[key]).length > 0 && <Sub key={key} title={key === 'primaryOutcomes' ? 'Primary outcomes' : key === 'secondaryOutcomes' ? 'Secondary outcomes' : 'Other outcomes'}>
            {arr(outcomes[key]).map((raw, i) => { const o = obj(raw); return <div className="outcome" key={i}>
              <div className="m">{str(o.timeFrame) ? cleanText(str(o.measure)).replace(/[.;:,\s]+$/, '') : cleanText(str(o.measure))}{str(o.timeFrame) && <span className="tf-inline"> – {str(o.timeFrame)}</span>}</div>
              {str(o.description) && <ul className="outcome-sub"><li>{cleanText(str(o.description))}</li></ul>}
            </div>; })}
          </Sub>)}
          {!outcomeCount && <div className="note">No outcome measures listed.</div>}
          {Boolean(trial.raw.hasResults) && <div className="note" style={{ marginTop: 8 }}>Results have been posted for this trial. <a href={`${trial.source_url}?tab=results`} target="_blank" rel="noreferrer">View results on ClinicalTrials.gov</a></div>}
        </Block>

        <Block id="sitemap" title="Sites map & competing trials nearby">
          <TrialSitesBlock trialId={trial.registry_id} titleOf={id => titles?.get(id) || id} hrefOf={trialHref} />
        </Block>

        <Block id="locations" title="Locations & contacts" count={locations.length}>
          {arr(contacts.centralContacts).length > 0 && <Sub title="Contacts">
            <div className="contact-grid">{arr(contacts.centralContacts).map((raw, i) => { const c = obj(raw); return <div className="box" key={i}><div className="box-title">{str(c.name) || 'Study contact'}</div><div className="t-meta">{[str(c.phone), str(c.email)].filter(Boolean).join(' · ')}</div></div>; })}</div>
          </Sub>}
          {arr(contacts.overallOfficials).length > 0 && <Sub title="Investigators">
            {arr(contacts.overallOfficials).map((raw, i) => { const c = obj(raw); return <div key={i} style={{ marginBottom: 6 }}><strong>{str(c.name)}</strong> <span className="t-meta">· {humanize(str(c.role))}{str(c.affiliation) ? ` · ${str(c.affiliation)}` : ''}</span></div>; })}
          </Sub>}
          <Sub title="Sites">
            {locations.length ? <>
              <div style={{ overflowX: 'auto' }}><table className="mini"><thead><tr><th>Facility</th><th>City</th><th>Country</th><th>Status</th></tr></thead>
                <tbody>{(showAllLocations ? locations : locations.slice(0, 30)).map((l, i) => <tr key={i}><td>{str(l.facility) || '—'}</td><td>{[str(l.city), str(l.state)].filter(Boolean).join(', ') || '—'}</td><td>{str(l.country) || '—'}</td><td>{humanize(str(l.status)) || '—'}</td></tr>)}</tbody>
              </table></div>
              {locations.length > 30 && !showAllLocations && <button className="btn" style={{ marginTop: 10 }} onClick={() => setShowAllLocations(true)}>Show all {locations.length} sites</button>}
            </> : <div className="note">No study sites listed.</div>}
          </Sub>
        </Block>

        {references.length + links.length > 0 && <Block id="references" title="References" count={references.length + links.length}>
          {references.map((r, i) => <div className="outcome" key={i}>
            <div style={{ fontSize: 13.5 }}>{str(r.citation)}</div>
            <div className="tf">{humanize(str(r.type))}{str(r.pmid) && <> · <a href={`https://pubmed.ncbi.nlm.nih.gov/${str(r.pmid)}/`} target="_blank" rel="noreferrer">PubMed {str(r.pmid)}</a></>}</div>
          </div>)}
          {links.map((l, i) => <div className="outcome" key={`l${i}`}><a href={str(l.url)} target="_blank" rel="noreferrer">{str(l.label) || str(l.url)}</a></div>)}
        </Block>}

        </>}

        {papers && papers.papers.length > 0 && <Block id="papers" title="Papers about this trial" count={papers.count}>
          <p className="t-meta" style={{ marginTop: 0 }}>Found on PubMed by the trial’s registry number{papers.count > papers.papers.length ? ` (newest ${papers.papers.length} of ${papers.count})` : ''}. Checked {fmtDate(papers.checked)}.</p>
          {papers.papers.map(pp => <div className="outcome" key={pp.pmid}>
            <a href={`https://pubmed.ncbi.nlm.nih.gov/${pp.pmid}/`} target="_blank" rel="noreferrer">{pp.title}</a>
            <div className="tf">{[pp.journal, pp.date, ...(pp.types || [])].filter(Boolean).join(' · ')}</div>
          </div>)}
        </Block>}

        {hasNews && <Block id="news" title="News & upcoming" count={trialNews.direct.length + trialNews.related.length}>
          {trialNews.upcoming.length > 0 && <Sub title="Coming up"><UpcomingList rows={trialNews.upcoming} /></Sub>}
          {trialNews.direct.length > 0 && <Sub title="News about this trial">
            <NewsList items={trialNews.direct} drugsById={drugsById} trialIds={trialIdSet} />
          </Sub>}
          {trialNews.related.length > 0 && <Sub title={`Sponsor news about the drug${trialNews.related.some(i => i.drug_ids.length > 1) ? 's' : ''} in this trial`}>
            <NewsList items={trialNews.related} drugsById={drugsById} trialIds={trialIdSet} limit={4} />
          </Sub>}
          {statements.length > 0 && <Sub title="Company statements about this trial">
            <ul className="prog-mentions">{statements.slice(0, 8).map((m, k) => <li key={k}>
              <div className="prog-mention-tags">{m.milestone && <span className="pill">{m.milestone}</span>}</div>
              <p>{tidyMention(m.text)}</p><MentionSource m={m} /></li>)}</ul>
          </Sub>}
          {trialDecks.length > 0 && <Sub title="From the sponsor’s investor presentations and reports">
            <DeckList views={trialDecks} drugsById={drugsById} limit={3} />
          </Sub>}
          {trialNews.direct.length + trialNews.related.length + trialDecks.length + statements.length === 0 && <p className="t-meta">No company press release about this trial has been found yet. The news agent reads the sponsors’ press and investor pages every night.</p>}
        </Block>}

      </div>

      <aside className="trial-aside">
        <section className="card aside-card">
          <h3>Trial details</h3>
          <dl className="dl">{details.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        </section>
        {keywords.length > 0 && <section className="card aside-card">
          <h3>Keywords</h3>
          <div className="chips">{keywords.map(k => <span key={k} className="chip">{k}</span>)}</div>
        </section>}
      </aside>
    </div>
  </>;
}

/* ---------- Change history page ---------- */
export function TrialHistory({ trial }: { trial: Trial }) {
  const allHistory = useHistory(true);
  // Nightly refreshes where nothing changed are left out.
  const history = (allHistory || []).filter(h => h.registry_id === trial.registry_id && (h.change_type !== 'updated' || diffOf(h).length > 0)).sort((a, b) => b.id - a.id);
  const updates = history.filter(h => h.change_type === 'updated' && diffOf(h).length > 0).length;
  return <>
    <section className="card trial-hero history-hero">
      <div className="hero-top">
        <div className="hero-tags">
          <span className="hero-id mono">{trial.registry_id}</span>
          <StatusPill status={trial.status} />
          <span className="tag plain">{trial.registry}</span>
        </div>
        <div className="trial-actions">
          <Link className="btn" href={trialHref(trial.registry_id)} style={{ textDecoration: 'none' }}>Trial details</Link>
          <a className="btn primary" href={trial.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none' }}>View on {trial.registry} <ExternalIcon /></a>
        </div>
      </div>
      <div className="hero-label" style={{ marginTop: 16 }}>Change history</div>
      <h1 style={{ marginTop: 6 }}>{trial.title}</h1>
      <div className="hero-meta" style={{ paddingBottom: 22 }}>
        <span><em>Sponsor</em>{trial.sponsor}</span>
        <span><em>Versions</em>{allHistory === null ? '…' : history.length}</span>
        <span><em>Updates by the sponsor</em>{allHistory === null ? '…' : updates}</span>
        <span><em>Last updated in registry</em>{fmtDate(trial.last_updated)}</span>
      </div>
    </section>
    <div style={{ marginTop: 16 }}>
      <Block id="history" title="Timeline">
          <div>
            {allHistory === null && <div className="note">Loading history…</div>}
            {allHistory !== null && history.length === 0 && <div className="note">No history recorded for this trial yet.</div>}
            {history.map(h => {
              const diff = diffOf(h);
              const isUpdate = h.change_type === 'updated';
              return <div className={`timeline-item ${isUpdate ? 'is-update' : 'is-first'}`} key={h.id}>
                <div className="tl-when">{fmtIST(h.detected_at)} IST{h.source_last_updated ? ` · registry updated ${fmtDate(h.source_last_updated)}` : ''}</div>
                <div className="tl-title">{isUpdate ? `${diff.length} change${diff.length === 1 ? '' : 's'} by the sponsor` : 'Added to the tracker'}</div>
                {isUpdate && <div className="tl-summary">{changeSummary(h, diff)}</div>}
                {isUpdate && <ChangeDetails diff={diff} />}
                {!isUpdate && <div className="note">First version of this record saved. Every later edit made in the registry is listed above it, with exactly what changed.</div>}
              </div>;
            })}
          </div>
        </Block>
    </div>
  </>;
}

/* ---------- CTIS / EudraCT records ---------- */
const EU_SECTIONS: Record<string, string> = {
  A: 'Protocol', B: 'Sponsor', C: 'Applicant', D: 'Investigational medicines', E: 'Trial design and condition',
  F: 'Population', G: 'Investigator networks', H: 'Ethics', N: 'Authority and ethics review', P: 'End of trial',
};

function EuBlocks({ trial, drugsById }: { trial: Trial; drugsById: Map<string, Drug> }) {
  const raw = trial.raw;
  const ov = obj(raw.overview);
  const fields = arr(raw.fields).map(f => arr(f)).map(([block, code, label, values]) => ({ block: str(block), code: str(code), label: str(label), value: str(arr(values)[0]) }));
  const groups = new Map<string, typeof fields>();
  fields.forEach(f => {
    const letter = f.code.charAt(0);
    const key = f.block && f.block.startsWith('D.IMP') ? f.block.replace('D.IMP:', 'Medicine') : (EU_SECTIONS[letter] || 'Other');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(f);
  });
  const isCtis = trial.registry === 'CTIS';
  return <>
    <Block id="interventions" title="Drugs" count={trial.interventions.length}>
      {trial.interventions.map((it, i) => { const ids = (trial.intervention_drug_ids || [])[i] || []; return <div className="box" key={i}>
        <div className="box-title">{str(it.name)} <span className="tag plain">Medicinal product</span></div>
        {arr(it.other_names).length > 0 && <div className="t-meta">Listed as: {arr(it.other_names).map(str).join(' · ')}</div>}
        {str(it.description) && <p>{str(it.description)}</p>}
        {ids.length > 0 && <div style={{ marginTop: 8 }}><span className="t-meta" style={{ marginRight: 6 }}>Drug profile:</span><DrugChips ids={ids} drugsById={drugsById} /></div>}
      </div>; })}
    </Block>

    {isCtis && str(ov.primaryEndPoint) && <Block id="endpoints" title="Endpoints">
      <Sub title="Primary endpoint"><p className="prose">{str(ov.primaryEndPoint)}</p></Sub>
      {str(ov.endPoint) && <Sub title="Secondary endpoints"><p className="prose">{str(ov.endPoint)}</p></Sub>}
    </Block>}

    <Block id="record" title="Registry record">
      {isCtis ? <>
        <p className="t-meta" style={{ marginTop: 0 }}>Summary fields from the CTIS public record. The full dossier (documents, sites, results) is on the CTIS portal.</p>
        <Facts items={[
          ['Title', str(ov.ctTitle)], ['Medical conditions', str(ov.conditions)], ['Products (as registered)', str(ov.product)],
          ['Trial region', str(ov.trialRegion) === '1' ? 'EU/EEA only' : str(ov.trialRegion) === '2' ? 'EU/EEA and non-EU/EEA' : '—'],
          ['Decision date', str(ov.decisionDateOverall) || '—'], ['Results', str(ov.resultsFirstReceived) || '—'],
        ]} />
      </> : fields.length ? [...groups.entries()].map(([group, rows]) => <Sub key={group} title={group}>
        <div style={{ overflowX: 'auto' }}><table className="mini"><tbody>{rows.map((f, i) => <tr key={i}><td className="mono nowrap" style={{ width: 90, color: 'var(--muted)' }}>{f.code}</td><td style={{ width: '38%' }}>{f.label}</td><td>{f.value}</td></tr>)}</tbody></table></div>
      </Sub>) : <div className="note">This record was collected before structured fields were stored. It will be filled on the next sync.</div>}
    </Block>
  </>;
}

/* ---------- National registries: ISRCTN, ANZCTR, IRCT (and ChiCTR, CTRI, jRCT when available) ---------- */
export const isNational = (registry: string) => NATIONAL_REGISTRIES.includes(registry);

type Site = { name: string; city: string; country: string };
type ResultLink = { label: string; url: string; date: string };
function nationalParts(trial: Trial) {
  const raw = trial.raw;
  const sites: Site[] = arr(raw.sites).map(x => obj(x)).map(o => ({ name: str(o.name), city: str(o.city), country: str(o.country) })).filter(x => x.name);
  const results: ResultLink[] = [
    ...arr(raw.outputs).map(x => obj(x)).map(o => ({ label: humanize(str(o.type).replace(/article$/, ' article')) || 'Output', url: str(o.url), date: str(o.date) })),
    ...arr(raw.results).map(x => obj(x)).map(o => ({ label: str(o.type) || 'Study result', url: str(o.doi) ? `https://doi.org/${str(o.doi)}` : '', date: '' })),
    ...arr(raw.publications).map(x => obj(x)).map(o => ({ label: str(o.title) || 'Publication', url: str(o.doi) ? `https://doi.org/${str(o.doi)}` : '', date: str(o.year) })),
  ].filter(r => r.url || r.label);
  const rows = arr(raw.sections).map(x => obj(x)).flatMap(sec => arr(sec.rows).map(r => arr(r)));
  const enrol = rows.find(r => /target (enrolment|sample size)/i.test(str(r[0])));
  return { sites, results, enrolment: enrol && str(enrol[1]) ? str(enrol[1]) : '—' };
}

function NationalBlocks({ trial, drugsById }: { trial: Trial; drugsById: Map<string, Drug> }) {
  const { sites, results } = nationalParts(trial);
  const sections = arr(trial.raw.sections).map(x => obj(x)).map(sec => ({ title: str(sec.title), rows: arr(sec.rows).map(r => arr(r)).filter(r => str(r[1]).trim()) })).filter(sec => sec.rows.length);
  const original = obj(trial.raw.original);
  return <>
    <Block id="interventions" title="Drugs" count={trial.interventions.length}>
      {trial.interventions.map((it, i) => { const ids = (trial.intervention_drug_ids || [])[i] || []; return <div className="box" key={i}>
        <div className="box-title">{str(it.name)} <span className="tag plain">{humanize(str(it.type))}</span></div>
        {str(it.description) && str(it.description) !== str(it.name) && <p>{str(it.description)}</p>}
        {ids.length > 0 && <div style={{ marginTop: 8 }}><span className="t-meta" style={{ marginRight: 6 }}>Drug profile:</span><DrugChips ids={ids} drugsById={drugsById} /></div>}
      </div>; })}
    </Block>
    {sites.length > 0 && <Block id="sites" title="Sites" count={sites.length}>
      <div style={{ overflowX: 'auto' }}><table className="mini"><thead><tr><th>Site</th><th>City</th><th>Country</th></tr></thead>
        <tbody>{sites.map((x, i) => <tr key={i}><td>{x.name}</td><td>{x.city || '—'}</td><td>{x.country || '—'}</td></tr>)}</tbody></table></div>
    </Block>}
    {results.length > 0 && <Block id="results" title="Results & papers" count={results.length}>
      <ul className="plainlist">{results.map((r, i) => <li key={i}>{r.url ? <a href={r.url} target="_blank" rel="noreferrer">{r.label} <ExternalIcon /></a> : r.label}{r.date && <span className="t-meta"> · {fmtDate(r.date)}</span>}</li>)}</ul>
    </Block>}
    <Block id="record" title="Registry record">
      <p className="t-meta" style={{ marginTop: 0 }}>Fields as published by {trial.registry}. <a href={trial.source_url} target="_blank" rel="noreferrer">Open the original record <ExternalIcon /></a></p>
      {sections.map(sec => <Sub key={sec.title} title={sec.title}>
        <div style={{ overflowX: 'auto' }}><table className="mini"><tbody>{sec.rows.map((r, i) => <tr key={i}><td style={{ width: '30%' }}>{str(r[0])}</td><td className="prose-cell">{str(r[1])}</td></tr>)}</tbody></table></div>
      </Sub>)}
      {Object.keys(original).length > 0 && <Sub title="Original wording (before translation)">
        <table className="mini"><tbody>{Object.entries(original).map(([k, v]) => <tr key={k}><td style={{ width: '30%' }}>{humanize(k.replace('interventions.', 'intervention '))}</td><td>{str(v)}</td></tr>)}</tbody></table>
      </Sub>}
    </Block>
  </>;
}

/* ---------- Registrations of the same trial in other registries ---------- */
const REG_LABEL: Record<string, string> = { 'ClinicalTrials.gov': 'NCT ID', CTIS: 'CTIS ID', EudraCT: 'EudraCT ID', ISRCTN: 'ISRCTN', ANZCTR: 'ANZCTR ID', IRCT: 'IRCT ID', ChiCTR: 'ChiCTR ID', CTRI: 'CTRI ID', jRCT: 'jRCT ID' };

function Registrations({ trial }: { trial: Trial }) {
  const regs = registrationsOf(trial);
  const primaryId = trial.group_id || trial.registry_id;
  const reasons = trial.link_reasons || [];
  const [open, setOpen] = useState(false);
  if (regs.length < 2) return null;
  return <div className="registrations">
    {!trial.is_primary && trial.is_primary !== undefined && <div className="reg-note">
      This is the <strong>{trial.registry}</strong> record of a trial that is also registered elsewhere. <Link href={trialHref(primaryId)}>Open the combined trial ({primaryId})</Link>
    </div>}
    <div className="reg-row">
      <span className="reg-label">Registered as</span>
      {regs.map(r => {
        const current = r.registry === trial.registry && r.id === trial.registry_id;
        const inner = <><span className="reg-name">{REG_LABEL[r.registry] || r.registry}</span><span className="mono">{r.id}</span>{r.id === primaryId && regs.length > 1 && <span className="reg-primary">primary</span>}</>;
        return current ? <span key={r.registry + r.id} className="reg-chip current" title="You are viewing this record">{inner}</span>
          : r.in_dataset ? <Link key={r.registry + r.id} className="reg-chip" href={trialHref(r.id)} title={`Open the ${r.registry} record`}>{inner}</Link>
          : <a key={r.registry + r.id} className="reg-chip ext" href={r.url} target="_blank" rel="noreferrer" title={`Listed by this trial; not in the tracked dataset. Opens ${r.registry}.`}>{inner} <ExternalIcon /></a>;
      })}
      {reasons.length > 0 && <button className="linklike reg-why" onClick={() => setOpen(v => !v)}>{open ? 'Hide' : 'Why combined?'}</button>}
    </div>
    {open && <ul className="reg-reasons">{reasons.map((r, i) => <li key={i}>{r.method === 'title' ? '⚠ ' : ''}{r.detail}{r.method === 'title' ? ' (matched on title only)' : ''}</li>)}</ul>}
  </div>;
}

/** Sponsor's own study ID and every secondary ID in one list, each with its kind (e.g. "PRO001 · Sponsor", "2023-503850-11-00 · CTIS"). */
const ID_KIND: Record<string, string> = { CTIS: 'CTIS', EUDRACT_NUMBER: 'EudraCT', NIH: 'NIH grant', FDA: 'FDA', REGISTRY: 'Registry', OTHER_GRANT: 'Grant', OTHER: 'Other' };
function otherStudyIds(ident: Record<string, unknown>) {
  const seen = new Set<string>();
  const ids: Array<{ id: string; kind: string }> = [];
  const add = (id: string, kind: string) => { const k = id.trim(); if (k && !seen.has(k.toLowerCase())) { seen.add(k.toLowerCase()); ids.push({ id: k, kind }); } };
  add(str(obj(ident.orgStudyIdInfo).id), 'Sponsor');
  arr(ident.secondaryIdInfos).forEach(x => { const o = obj(x); add(str(o.id), ID_KIND[str(o.type)] || str(o.domain) || humanize(str(o.type)) || 'Other'); });
  if (!ids.length) return '—';
  return <span className="idlist">{ids.map(x => <span key={x.id}><span className="mono">{x.id}</span> <span className="t-meta">{x.kind}</span></span>)}</span>;
}


/* ---------- PubMed papers that report this trial's registry number (trial_papers.json) ---------- */
type TrialPaper = { pmid: string; title: string; journal: string; date: string; types?: string[] };
type TrialPapersEntry = { checked: string; count: number; papers: TrialPaper[] };
let papersFile: Promise<Record<string, TrialPapersEntry>> | null = null;
function useTrialPapers(id: string): TrialPapersEntry | null {
  const [entry, setEntry] = useState<TrialPapersEntry | null>(null);
  useEffect(() => {
    if (!papersFile) papersFile = loadJson<{ trials: Record<string, TrialPapersEntry> }>('trial_papers').then(d => d.trials || {}).catch(() => ({}));
    let live = true;
    papersFile.then(m => { if (live) setEntry(m[id] || null); });
    return () => { live = false; };
  }, [id]);
  return entry;
}
