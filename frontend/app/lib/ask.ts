/**
 * "Ask" box: plain-English questions answered from the tracked data, in the browser, with no AI service.
 * The question is read for drugs, companies, phases, statuses, countries, conditions, registries, years and
 * what kind of answer is wanted (a count, a list, or a breakdown). Every answer lists the trials it used.
 */
import type { Company, Drug, Trial } from './data';
import { registrationsOf, sponsorGroup } from './data';

export type Filter = { kind: string; label: string; test: (t: Trial) => boolean };
export type Parsed = { filters: Filter[]; groupBy: 'phase' | 'status' | 'sponsor' | 'country' | 'drug' | 'year' | 'registry' | null; wantsCount: boolean; unknown: string[] };

const STATUS: Array<[RegExp, string, string[]]> = [
  [/\b(recruiting|enrolling|open)\b/, 'Recruiting', ['RECRUITING', 'ENROLLING_BY_INVITATION']],
  [/\bnot yet (recruiting|started)|\bupcoming trials?\b|\bplanned\b/, 'Not yet recruiting', ['NOT_YET_RECRUITING']],
  [/\b(active|ongoing|running|in progress)\b/, 'Active or recruiting', ['RECRUITING', 'NOT_YET_RECRUITING', 'ACTIVE_NOT_RECRUITING', 'ENROLLING_BY_INVITATION', 'ONGOING']],
  [/\b(completed|finished|ended)\b/, 'Completed', ['COMPLETED']],
  [/\b(terminated|stopped|halted)\b/, 'Terminated', ['TERMINATED']],
  [/\bwithdrawn\b/, 'Withdrawn', ['WITHDRAWN']],
];
const CONDITIONS: Array<[RegExp, string, RegExp]> = [
  [/\b(pcos|polycystic)\b/, 'PCOS', /polycystic|pcos/i],
  [/\bendometriosis\b/, 'Endometriosis', /endometriosis/i],
  [/(^|[^a-z])(male infertility|male factor|azoosperm\w*|oligo\w*sperm\w*|sperm)\b/, 'Male infertility', /(^|[^a-z])male\b|sperm|azoosperm|oligozoo|oligoasth/i],
  [/\bpoor (ovarian )?respon\w*|\blow responder\w*|diminished ovarian reserve/, 'Poor responders', /poor (ovarian )?respon|low respon|diminished ovarian|ovarian reserve/i],
  [/\b(recurrent )?implantation failure\b|\brif\b/, 'Implantation failure', /implantation failure/i],
  [/\b(recurrent )?(miscarriage|pregnancy loss)\b/, 'Pregnancy loss', /miscarriage|pregnancy loss/i],
  [/\bfrozen(-| )?(thawed )?embryo|\bfet\b/, 'Frozen embryo transfer', /frozen|thawed|\bfet\b/i],
  [/\bluteal\b/, 'Luteal phase support', /luteal/i],
  [/\bovulation induction\b|\banovulat\w*/, 'Ovulation induction', /ovulation induction|anovulat/i],
  [/\b(iui|intrauterine insemination)\b/, 'IUI', /\biui\b|intrauterine insemination/i],
  [/\bohss\b|hyperstimulation/, 'OHSS', /ohss|hyperstimulation/i],
  [/\b(oocyte|egg) donation\b|\bdonor\b/, 'Oocyte donation', /donat|donor/i],
  [/\bthin endometrium\b|\bendometrial thickness\b/, 'Thin endometrium', /thin endometri|endometrial thickness/i],
];
const REGISTRIES: Array<[RegExp, string]> = [
  [/\b(clinicaltrials\.gov|ct\.gov|us registry)\b/, 'ClinicalTrials.gov'], [/\bctis\b/, 'CTIS'], [/\beudract\b/, 'EudraCT'],
  [/\bisrctn\b/, 'ISRCTN'], [/\banzctr\b/, 'ANZCTR'], [/\birct\b/, 'IRCT'],
];
const COUNTRY_ALIASES: Record<string, string> = { usa: 'United States', us: 'United States', america: 'United States', uk: 'United Kingdom', britain: 'United Kingdom', england: 'United Kingdom', korea: 'Korea, Republic of', iran: 'Iran', vietnam: 'Vietnam' };
const STOP = new Set('a an and are as at be by did do does for from give how i in is it list many me of on or show tell that the their there these this to trials trial studies study what when where which who with any all about drug drugs company companies number count compare versus vs per each phase phases running results sponsored sponsor sponsors country countries run runs studied studying started starting support transfer year years tested testing patients women men please now currently ongoing'.split(' '));

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const word = (s: string) => new RegExp(`(^|[^a-z0-9])${esc(s.toLowerCase())}([^a-z0-9]|$)`);

export function parseQuestion(question: string, data: { drugs: Drug[]; companies: Company[]; countries: string[] }): Parsed {
  const q = ` ${question.toLowerCase().replace(/[’']/g, "'")} `;
  let rest = q;
  const take = (re: RegExp) => { rest = rest.replace(re, ' '); };
  const filters: Filter[] = [];

  // Drugs (name, other names, brands), longest names first so "follitropin delta" beats "follitropin"
  const drugNames: Array<[string, Drug]> = [];
  data.drugs.filter(d => !d.generic).forEach(d => {
    const names = [d.name, ...((d.auto?.alias?.value as string[] | undefined) || []), ...((d.auto?.brand_name?.value as string[] | undefined) || [])];
    names.filter(n => typeof n === 'string' && n.length >= 4).forEach(n => drugNames.push([n.toLowerCase(), d]));
  });
  drugNames.sort((a, b) => b[0].length - a[0].length);
  const foundDrugs = new Map<string, Drug>();
  for (const [n, d] of drugNames) if (word(n).test(rest)) { foundDrugs.set(d.id, d); take(new RegExp(esc(n), 'g')); }
  if (foundDrugs.size) {
    const ids = [...foundDrugs.keys()];
    filters.push({ kind: 'drug', label: [...foundDrugs.values()].map(d => d.name).join(' or '), test: t => (t.drug_ids || []).some(id => ids.includes(id)) });
  }
  // Companies
  const comps = data.companies.filter(c => c.name.length >= 4).sort((a, b) => b.name.length - a.name.length);
  for (const c of comps) {
    const short = c.name.toLowerCase().replace(/\b(pharmaceuticals?|pharma|inc|ltd|gmbh|ag|s\.?a\.?|a\/s|plc|llc|co)\b\.?/g, '').trim();
    if (short.length >= 4 && word(short).test(rest)) {
      filters.push({ kind: 'company', label: c.name, test: t => t.company_id === c.id });
      take(new RegExp(esc(short), 'g'));
      break;
    }
  }
  // Phase
  const ph = [...rest.matchAll(/phase\s*(iv|i{1,3}|[1-4])\b/g)].map(m => ({ i: '1', ii: '2', iii: '3', iv: '4' } as Record<string, string>)[m[1]] || m[1]);
  if (ph.length) {
    filters.push({ kind: 'phase', label: `Phase ${ph.join(' or ')}`, test: t => t.phase.some(p => ph.includes((p.match(/(\d)/) || [])[1] || '')) });
    take(/phase\s*(iv|i{1,3}|[1-4])\b/g);
  } else if (/\blate[- ]stage\b/.test(rest)) {
    filters.push({ kind: 'phase', label: 'Phase 3 or 4', test: t => t.phase.some(p => /[34]/.test(p)) }); take(/late[- ]stage/g);
  } else if (/\bearly[- ]stage\b/.test(rest)) {
    filters.push({ kind: 'phase', label: 'Phase 1 or 2', test: t => t.phase.some(p => /[12]/.test(p)) }); take(/early[- ]stage/g);
  }
  // Status
  for (const [re, label, codes] of STATUS) if (re.test(rest)) { filters.push({ kind: 'status', label, test: t => codes.includes(t.status) }); take(new RegExp(re.source, 'g')); break; }
  // Sponsor type
  if (/\b(industry|commercial|pharma)\b/.test(rest)) { filters.push({ kind: 'sponsor', label: 'Industry sponsors', test: t => sponsorGroup(t.sponsor_type) === 'industry' }); take(/\b(industry|commercial|pharma)\b/g); }
  else if (/\b(academic|university|hospital|investigator)/.test(rest)) { filters.push({ kind: 'sponsor', label: 'Academic / hospital sponsors', test: t => sponsorGroup(t.sponsor_type) !== 'industry' }); take(/\b(academic|university|hospital|investigator)\w*/g); }
  // Countries
  const countries = new Set<string>();
  data.countries.forEach(c => { if (c.length >= 4 && word(c).test(rest)) countries.add(c); });
  Object.entries(COUNTRY_ALIASES).forEach(([a, c]) => { if (word(a).test(rest) && data.countries.includes(c)) countries.add(c); });
  if (countries.size) {
    const list = [...countries];
    filters.push({ kind: 'country', label: list.join(' or '), test: t => t.country_names.some(c => list.includes(c)) });
    list.forEach(c => take(new RegExp(esc(c.toLowerCase()), 'g')));
    Object.keys(COUNTRY_ALIASES).forEach(a => take(word(a)));
  }
  // Conditions
  for (const [re, label, inTrial] of CONDITIONS) if (re.test(rest)) {
    filters.push({ kind: 'condition', label, test: t => inTrial.test(`${t.title} ${t.conditions.join(' ')}`) }); take(new RegExp(re.source, 'g'));
  }
  // Registry
  for (const [re, reg] of REGISTRIES) if (re.test(rest)) { filters.push({ kind: 'registry', label: reg, test: t => registrationsOf(t).some(r => r.registry === reg) }); take(new RegExp(re.source, 'g')); }
  // Years (trial start)
  const between = rest.match(/\b(?:from|between)\s+(20\d{2})\s+(?:to|and|-)\s+(20\d{2})\b/);
  const since = rest.match(/\b(?:since|after|from)\s+(20\d{2})\b/);
  const inYear = rest.match(/\b(?:in|during)\s+(20\d{2})\b/);
  if (between) { const [a, b] = [between[1], between[2]]; filters.push({ kind: 'year', label: `Started ${a}–${b}`, test: t => !!t.start_date && t.start_date.slice(0, 4) >= a && t.start_date.slice(0, 4) <= b }); take(/\b(?:from|between)\s+20\d{2}\s+(?:to|and|-)\s+20\d{2}\b/g); }
  else if (since) { const a = since[1]; filters.push({ kind: 'year', label: `Started ${a} or later`, test: t => !!t.start_date && t.start_date.slice(0, 4) >= a }); take(/\b(?:since|after|from)\s+20\d{2}\b/g); }
  else if (inYear) { const a = inYear[1]; filters.push({ kind: 'year', label: `Started in ${a}`, test: t => !!t.start_date && t.start_date.startsWith(a) }); take(/\b(?:in|during)\s+20\d{2}\b/g); }
  // Results
  if (/\b(with|have|has|posted) results\b|\bresults posted\b/.test(rest)) { filters.push({ kind: 'results', label: 'Results posted', test: t => Boolean(t.raw?.hasResults || t.raw?.results_posted) }); take(/\b(with|have|has|posted) results\b|\bresults posted\b/g); }

  const groupBy: Parsed['groupBy'] = /\bby phase|per phase|each phase|which phases?\b/.test(q) ? 'phase'
    : /\bby status|per status\b/.test(q) ? 'status'
    : /\bby (sponsor|company)|which (companies|sponsors)|top (companies|sponsors)|who (runs|sponsors)/.test(q) ? 'sponsor'
    : /\bby country|which countries|per country|where\b/.test(q) ? 'country'
    : /\bby drug|which drugs|top drugs|per drug\b/.test(q) ? 'drug'
    : /\bby year|per year|over time|each year\b/.test(q) ? 'year'
    : /\bby registry|which registr/.test(q) ? 'registry' : null;
  const wantsCount = /\bhow many|number of|count\b/.test(q);
  const unknown = rest.replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter(w => w.length > 2 && !STOP.has(w) && !/^\d+$/.test(w));
  return { filters, groupBy, wantsCount, unknown: [...new Set(unknown)] };
}

export function groupKey(t: Trial, by: NonNullable<Parsed['groupBy']>, drugName: (id: string) => string): string[] {
  switch (by) {
    case 'phase': return t.phase.length ? t.phase : ['Not stated'];
    case 'status': return [t.status || 'UNKNOWN'];
    case 'sponsor': return [t.sponsor || 'Unknown'];
    case 'country': return t.country_names.length ? t.country_names : ['Not stated'];
    case 'drug': return (t.drug_ids || []).map(drugName);
    case 'year': return [t.start_date ? t.start_date.slice(0, 4) : 'Not stated'];
    case 'registry': return registrationsOf(t).map(r => r.registry);
  }
}

export const EXAMPLES = [
  'How many Phase 3 trials of letrozole are recruiting?',
  'Industry Phase 3 trials by drug',
  'Which companies run trials of follitropin alfa?',
  'Recruiting PCOS trials in Egypt',
  'Which drugs are studied in endometriosis trials?',
  'Phase 2 trials in poor responders by country',
];
