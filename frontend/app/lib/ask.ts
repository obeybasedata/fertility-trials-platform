/**
 * "Ask" box: plain-English questions answered from the tracked data, in the browser, with no paid AI service.
 *
 * How a question is read:
 *  1. Everyday wording is rewritten to the terms the tracker uses ("test tube baby" → IVF, "looking for
 *     volunteers" → recruiting, "big pharma" → industry, "vs" → compare …).
 *  2. Misspelt words are corrected against the words the data actually contains (drug, company, country
 *     names and the words in trial titles and conditions).
 *  3. The question is read for trial IDs, drugs, drug classes, companies, phases, statuses, sponsor types,
 *     countries and regions (with "except …"), conditions, registries, dates (absolute and relative),
 *     size, results, study type, and what kind of answer is wanted: a count, a list, a breakdown, the
 *     newest / largest / ending-soon trials, or a comparison.
 *  4. Any other meaningful words are matched against the trials' own text, with related terms, and the
 *     best matches are ranked first.
 *  5. The answer is written as sentences from the matching trials, and every trial used is listed.
 */
import type { Company, Drug, Trial } from './data';
import { registrationsOf, sponsorGroup } from './data';

export type Filter = { kind: string; label: string; test: (t: Trial) => boolean };
export type GroupBy = 'phase' | 'status' | 'sponsor' | 'country' | 'drug' | 'year' | 'registry' | 'condition' | 'class';
export type SortKey = 'newest' | 'oldest' | 'largest' | 'smallest' | 'ending' | 'updated';
export type Compare = { kind: string; items: Array<{ label: string; test: (t: Trial) => boolean }> };
export type Parsed = {
  filters: Filter[];
  groupBy: GroupBy | null;
  wantsCount: boolean;
  sort: SortKey | null;
  limit: number | null;
  compare: Compare | null;
  /** Trial IDs named in the question. */
  lookup: string[];
  /** Free words matched against the trials' own text (with related terms). */
  text: string[];
  corrections: Array<{ from: string; to: string }>;
  unknown: string[];
  followUp: boolean;
};
export type AskData = { drugs: Drug[]; companies: Company[]; countries: string[]; trials: Trial[] };

// ---------------------------------------------------------------------------------------------------------
// Vocabulary
// ---------------------------------------------------------------------------------------------------------
const STATUS: Array<[RegExp, string, string[]]> = [
  [/\bnot yet (recruiting|started|open)|\bupcoming\b|\bplanned\b|\byet to start\b|\babout to start\b/, 'Not yet recruiting', ['NOT_YET_RECRUITING']],
  [/\b(recruiting|enrolling|open)\b(?!-|\s+to\b)/, 'Recruiting', ['RECRUITING', 'ENROLLING_BY_INVITATION']],
  [/\b(active|ongoing|in progress|current)\b/, 'Active or recruiting', ['RECRUITING', 'NOT_YET_RECRUITING', 'ACTIVE_NOT_RECRUITING', 'ENROLLING_BY_INVITATION', 'ONGOING']],
  [/\bcompleted\b/, 'Completed', ['COMPLETED']],
  [/\bterminated\b/, 'Terminated', ['TERMINATED']],
  [/\bwithdrawn\b/, 'Withdrawn', ['WITHDRAWN']],
  [/\bsuspended\b/, 'Suspended', ['SUSPENDED']],
];
const CONDITIONS: Array<[RegExp, string, RegExp]> = [
  [/\b(pcos|polycystic)\b/, 'PCOS', /polycystic|pcos/i],
  [/\bendometriosis\b/, 'Endometriosis', /endometriosis/i],
  [/(^|[^a-z])(male infertility|male factor|azoosperm\w*|oligo\w*sperm\w*)\b/, 'Male infertility', /(^|[^a-z])male\b|sperm|azoosperm|oligozoo|oligoasth/i],
  [/\bpoor (ovarian )?respon\w*|\blow responder\w*|diminished ovarian reserve/, 'Poor responders', /poor (ovarian )?respon|low respon|diminished ovarian|ovarian reserve/i],
  [/\b(recurrent )?implantation failure\b|\brif\b/, 'Implantation failure', /implantation failure/i],
  [/\b(recurrent )?(miscarriage|pregnancy loss)\b/, 'Pregnancy loss', /miscarriage|pregnancy loss|abortion/i],
  [/\bfrozen(-| )?(thawed )?embryo|\bfet\b/, 'Frozen embryo transfer', /frozen|thawed|\bfet\b/i],
  [/\bluteal\b/, 'Luteal phase support', /luteal/i],
  [/\bovulation induction\b|\banovulat\w*/, 'Ovulation induction', /ovulation induction|anovulat/i],
  [/\b(iui|intrauterine insemination)\b/, 'IUI', /\biui\b|intrauterine insemination/i],
  [/\bohss\b|hyperstimulation/, 'OHSS', /ohss|hyperstimulation/i],
  [/\b(oocyte|egg) donation\b/, 'Oocyte donation', /donat|donor/i],
  [/\bthin endometrium\b|\bendometrial thickness\b/, 'Thin endometrium', /thin endometri|endometrial thickness/i],
  [/\bfertility preservation\b/, 'Fertility preservation', /fertility preservation|cryopreserv|vitrif|oocyte freez|egg freez/i],
  [/\bunexplained infertility\b/, 'Unexplained infertility', /unexplained/i],
  [/\b(uterine )?fibroids?\b|\bleiomyoma\w*/, 'Fibroids', /fibroid|leiomyom|myoma/i],
  [/\badenomyosis\b/, 'Adenomyosis', /adenomyosis/i],
  [/\bendometritis\b/, 'Chronic endometritis', /endometritis/i],
  [/\bpremature ovarian (insufficiency|failure)\b|\bpoi\b|\bearly menopause\b/, 'Premature ovarian insufficiency', /premature ovarian|\bpoi\b|ovarian insufficiency|ovarian failure/i],
  [/\bhypogonadism\b|\blow testosterone\b/, 'Hypogonadism', /hypogonad/i],
  [/\bicsi\b/, 'ICSI', /icsi|intracytoplasmic/i],
  [/\bivf\b/, 'IVF', /\bivf\b|in vitro|in-vitro|assisted reproduct|\bart\b|embryo transfer|icsi/i],
];
const REGISTRIES: Array<[RegExp, string]> = [
  [/\b(clinicaltrials\.gov|ct\.gov|us registry)\b/, 'ClinicalTrials.gov'], [/\bctis\b/, 'CTIS'], [/\beudract\b/, 'EudraCT'],
  [/\bisrctn\b/, 'ISRCTN'], [/\banzctr\b/, 'ANZCTR'], [/\birct\b/, 'IRCT'],
];
const COUNTRY_ALIASES: Record<string, string> = {
  usa: 'United States', 'u.s.': 'United States', america: 'United States', american: 'United States', 'united states of america': 'United States',
  uk: 'United Kingdom', britain: 'United Kingdom', british: 'United Kingdom', england: 'United Kingdom',
  korea: 'Korea, Republic of', 'south korea': 'Korea, Republic of', korean: 'Korea, Republic of', iran: 'Iran', iranian: 'Iran', vietnam: 'Vietnam',
  indian: 'India', chinese: 'China', egyptian: 'Egypt', turkish: 'Turkey', türkiye: 'Turkey', turkiye: 'Turkey', spanish: 'Spain', italian: 'Italy',
  french: 'France', german: 'Germany', danish: 'Denmark', swedish: 'Sweden', belgian: 'Belgium', dutch: 'Netherlands', holland: 'Netherlands',
  japanese: 'Japan', australian: 'Australia', canadian: 'Canada', brazilian: 'Brazil', mexican: 'Mexico', pakistani: 'Pakistan', israeli: 'Israel',
  greek: 'Greece', polish: 'Poland', russian: 'Russian Federation', russia: 'Russian Federation', saudi: 'Saudi Arabia', emirates: 'United Arab Emirates', uae: 'United Arab Emirates',
};
const REGIONS: Record<string, string[]> = {
  europe: ['Austria', 'Belgium', 'Bulgaria', 'Croatia', 'Cyprus', 'Czechia', 'Czech Republic', 'Denmark', 'Estonia', 'Finland', 'France', 'Germany', 'Greece', 'Hungary', 'Iceland', 'Ireland', 'Italy', 'Latvia', 'Lithuania', 'Luxembourg', 'Malta', 'Netherlands', 'Norway', 'Poland', 'Portugal', 'Romania', 'Slovakia', 'Slovenia', 'Spain', 'Sweden', 'Switzerland', 'United Kingdom', 'Serbia', 'Ukraine', 'Belarus', 'Russian Federation'],
  asia: ['China', 'India', 'Japan', 'Korea, Republic of', 'Vietnam', 'Thailand', 'Taiwan', 'Singapore', 'Malaysia', 'Indonesia', 'Philippines', 'Pakistan', 'Bangladesh', 'Hong Kong', 'Sri Lanka', 'Nepal'],
  'middle east': ['Iran', 'Iraq', 'Israel', 'Jordan', 'Lebanon', 'Saudi Arabia', 'United Arab Emirates', 'Qatar', 'Kuwait', 'Oman', 'Bahrain', 'Turkey', 'Syria', 'Yemen', 'Egypt'],
  africa: ['Egypt', 'Nigeria', 'South Africa', 'Kenya', 'Ghana', 'Ethiopia', 'Tunisia', 'Morocco', 'Algeria', 'Uganda', 'Tanzania', 'Sudan'],
  'latin america': ['Brazil', 'Mexico', 'Argentina', 'Chile', 'Colombia', 'Peru', 'Venezuela', 'Ecuador', 'Uruguay', 'Paraguay', 'Bolivia', 'Cuba', 'Guatemala'],
  'north america': ['United States', 'Canada', 'Mexico'],
  scandinavia: ['Denmark', 'Sweden', 'Norway', 'Finland', 'Iceland'],
  'nordic countries': ['Denmark', 'Sweden', 'Norway', 'Finland', 'Iceland'],
};
/** Drug-class words → test on the drug's class, therapy class and name. */
const CLASS_WORDS: Array<[RegExp, string, RegExp]> = [
  [/\bgnrh antagonists?\b/, 'GnRH antagonists', /gnrh antagonist/i],
  [/\bgnrh agonists?\b/, 'GnRH agonists', /gnrh agonist/i],
  [/\bgonadotroph?ins?\b|\bfsh\b/, 'Gonadotropins', /gonadotropin|\bfsh\b|\blh\b|\bhcg\b|\bhmg\b|follitropin|menotropin|choriogonadotropin|lutropin/i],
  [/\baromatase inhibitors?\b/, 'Aromatase inhibitors', /aromatase/i],
  [/\bserms?\b|\bselective estrogen receptor modulators?\b/, 'SERMs', /selective estrogen receptor modulator|\bserm\b/i],
  [/\bprogestins?\b|\bprogestogens?\b|\bprogestagens?\b/, 'Progestogens', /progest/i],
  [/\b(o)?estrogens?\b/, 'Estrogens', /estrogen|estradiol/i],
  [/\bandrogens?\b/, 'Androgens', /androgen|testosterone|dhea/i],
  [/\b(supplements?|nutraceuticals?)\b/, 'Supplements', /supplement|vitamin|antioxidant|inositol|coenzyme|melatonin|omega/i],
  [/\bantioxidants?\b/, 'Antioxidants', /antioxidant/i],
  [/\bvitamins?\b/, 'Vitamins', /vitamin/i],
  [/\bglp-?1\b/, 'GLP-1 drugs', /glp-1/i],
  [/\bgrowth hormone\b/, 'Growth hormone', /growth hormone|somatropin/i],
  [/\binsulin sensiti[sz]\w*\b/, 'Insulin sensitisers', /insulin sensiti|biguanide|metformin/i],
  [/\b(anticoagulants?|blood thinners?|antiplatelets?)\b/, 'Blood thinners', /anticoagul|antiplatelet|heparin|aspirin/i],
  [/\b(cortico)?steroids?\b/, 'Corticosteroids', /corticosteroid|prednis|dexamethasone|hydrocortisone/i],
  [/\b(antibod(y|ies)|biologics?|monoclonal)\b/, 'Antibodies / biologics', /antibod|monoclonal|-mab\b/i],
  [/\bdopamine agonists?\b/, 'Dopamine agonists', /dopamine agonist|cabergoline|bromocriptine/i],
  [/\b(pde5 inhibitors?|pde-5)\b/, 'PDE5 inhibitors', /pde5|sildenafil|tadalafil/i],
  [/\boxytocin (receptor )?antagonists?\b/, 'Oxytocin antagonists', /oxytocin (receptor )?antagonist|atosiban|nolasiban/i],
  [/\b(prp|platelet[- ]rich plasma)\b/, 'Platelet-rich plasma', /platelet|prp/i],
  [/\bstem cells?\b/, 'Stem cells', /stem cell|mesenchymal/i],
];
/** Related words used for free-text matching. */
const CONCEPTS: Record<string, string[]> = {
  ivf: ['ivf', 'in vitro', 'in-vitro', 'icsi', 'assisted reproduct', 'embryo transfer'],
  egg: ['oocyte', 'egg'], eggs: ['oocyte', 'egg'], sperm: ['sperm', 'semen', 'male'], semen: ['sperm', 'semen'],
  embryo: ['embryo', 'blastocyst'], uterus: ['uter', 'endometri', 'womb'], womb: ['uter', 'endometri'],
  obesity: ['obes', 'overweight', 'weight', 'bmi'], weight: ['obes', 'overweight', 'weight', 'bmi'],
  diabetes: ['diabet', 'insulin', 'glucose'], thyroid: ['thyroid', 'levothyrox', 'hashimoto'],
  pregnancy: ['pregnan', 'live birth', 'gestation'], birth: ['live birth', 'birth'], baby: ['live birth', 'pregnan'],
  pain: ['pain', 'analges', 'dysmenorr'], anxiety: ['anxiety', 'stress', 'anxiolytic'], stress: ['stress', 'anxiety'],
  ovaries: ['ovar'], ovary: ['ovar'], ovarian: ['ovar'], hormone: ['hormon'], hormones: ['hormon'],
  inflammation: ['inflamm'], immune: ['immun'], infection: ['infect', 'antibiot'], cancer: ['cancer', 'oncolog', 'tumou', 'tumor'],
  trigger: ['trigger', 'hcg', 'final oocyte maturation'], stimulation: ['stimulat'], quality: ['quality'],
};
const STOP = new Set(`a an and are as at be by did do does for from give how i in is it list many me my of on or show tell that the their there these this to
trials trial studies study what whats when where which who whom whose why with any all about drug drugs medicine medicines medication medications treatment treatments
therapy therapies company companies firm firms number count compare comparison versus vs per each phase phases running results sponsored sponsor sponsors country countries
run runs runs studied studying started starting start starts support transfer year years tested testing test patients patient women woman men man people participants
please now currently ongoing can could would should will may might shall know want need find finding looking look get see tell say give gives
there their they them those these have has had been being were was am also just only more most less least than then into over under between after
before since during every other some such same much very really still yet ever near around using used use uses new old good best top high low
up down out off its it's i'm im you your we our us one ones kind type types sort related regarding involving include includes including
done doing make made going go goes like lot lots well right okay ok hi hello hey thanks thank exactly overall total so far ago
clinical research investigation investigations data info information details detail tracker database registered registration list listed
which ones please kindly tell show give find let lets let's
last past next previous coming month months week weeks day days today yesterday tomorrow
open anything something everything nothing update updates news happening doing status latest
fertility infertility infertile reproductive reproduction subfertility subfertile`.split(/\s+/).filter(Boolean));
const FOLLOW_UP = /^\s*(and|also|what about|how about|only|just|now|but|same|of those|of them|among (them|those)|in those|from those|then|ok(ay)?,?\s+(and|now)|filter|narrow)\b/;

// ---------------------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------------------
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const word = (s: string) => new RegExp(`(^|[^a-z0-9])${esc(s.toLowerCase())}([^a-z0-9]|$)`);
const NUM_WORDS: Record<string, string> = { one: '1', two: '2', three: '3', four: '4', five: '5', six: '6', seven: '7', eight: '8', nine: '9', ten: '10', twenty: '20', fifty: '50', hundred: '100', thousand: '1000' };
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const monthYear = (d?: string | null) => d && /^\d{4}-\d{2}/.test(d) ? `${MONTHS[+d.slice(5, 7) - 1] || ''} ${d.slice(0, 4)}`.trim() : d ? d.slice(0, 4) : '';
const today = () => new Date().toISOString().slice(0, 10);
const addMonths = (iso: string, m: number) => { const d = new Date(iso + 'T00:00:00Z'); d.setUTCMonth(d.getUTCMonth() + m); return d.toISOString().slice(0, 10); };

/** Planned or actual number of participants, from whichever registry the record came from. */
export function enrollmentOf(t: Trial): number | null {
  const raw = (t.raw || {}) as Record<string, any>;
  const ct = raw.protocolSection?.designModule?.enrollmentInfo?.count;
  if (typeof ct === 'number') return ct;
  const ctis = raw.overview?.totalNumberEnrolled;
  if (ctis && /^\d+$/.test(String(ctis))) return +ctis;
  if (Array.isArray(raw.fields)) {
    const f = raw.fields.find((r: any[]) => r[1] === 'F.4.2.2') || raw.fields.find((r: any[]) => r[1] === 'F.4.1');
    const v = f && Array.isArray(f[3]) ? String(f[3][0] || '') : '';
    if (/^\d+$/.test(v)) return +v;
  }
  const nat = raw.target_size || raw.enrolment || raw.sample_size;
  if (nat && /^\d+/.test(String(nat))) return parseInt(String(nat), 10);
  return null;
}

export const sponsorGroupOf = (t: Trial) => sponsorGroup(t.sponsor_type);
/** Start date, read from the registry record when the stored field is empty. */
export function startOf(t: Trial): string | null {
  return t.start_date || ((t.raw as any)?.protocolSection?.statusModule?.startDateStruct?.date as string | undefined) || null;
}
/** Age range in years that the trial accepts, where the registry states it. */
export function agesOf(t: Trial): { min: number | null; max: number | null } | null {
  const e = (t.raw as any)?.protocolSection?.eligibilityModule;
  if (!e) return null;
  const yrs = (v?: string) => { if (!v) return null; const m = v.match(/(\d+)\s*(year|month|week|day)/i); if (!m) return null; const n = +m[1]; return /year/i.test(m[2]) ? n : /month/i.test(m[2]) ? n / 12 : 0; };
  return { min: yrs(e.minimumAge), max: yrs(e.maximumAge) };
}

function editDistance(a: string, b: string, max: number): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  const d: number[][] = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) {
    let rowMin = Infinity;
    for (let j = 1; j <= b.length; j++) {
      const c = a[i - 1] === b[j - 1] ? 0 : 1;
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
      rowMin = Math.min(rowMin, d[i][j]);
    }
    if (rowMin > max) return max + 1;
  }
  return d[a.length][b.length];
}

const trialTextCache = new WeakMap<Trial, string>();
/** Lower-case searchable text of a trial: title, conditions, interventions, sponsor. */
export function trialText(t: Trial): string {
  let s = trialTextCache.get(t);
  if (s === undefined) {
    const iv = (t.interventions || []).map(i => [i.name, ...(Array.isArray(i.other_names) ? i.other_names : [])].join(' ')).join(' ');
    s = ` ${t.title} ${(t.conditions || []).join(' ')} ${iv} ${t.sponsor} ${(t.drug_ids || []).join(' ').replace(/-/g, ' ')} `.toLowerCase();
    trialTextCache.set(t, s);
  }
  return s;
}
const stem = (w: string) => w.length > 5 ? w.slice(0, Math.max(5, w.length - 3)) : w.replace(/s$/, '');
const termsFor = (w: string) => CONCEPTS[w] || [stem(w)];
const hasTerm = (text: string, term: string) => new RegExp(`(^|[^a-z0-9])${esc(term)}`).test(text);

type Vocab = { known: Set<string>; ranked: Map<string, number> };
let vocabCache: { key: AskData; v: Vocab } | null = null;
/** Every word the data knows, with a weight (names beat words that only appear in trial titles). */
function vocabulary(data: AskData): Vocab {
  if (vocabCache?.key === data) return vocabCache.v;
  const ranked = new Map<string, number>();
  const add = (text: string, w: number) => text.toLowerCase().split(/[^a-z0-9-]+/).forEach(x => { if (x.length >= 3) ranked.set(x, (ranked.get(x) || 0) + w); });
  data.drugs.forEach(d => { add(d.name, 1000); ((d.auto?.alias?.value as string[]) || []).forEach(n => typeof n === 'string' && add(n, 500)); ((d.auto?.brand_name?.value as string[]) || []).forEach(n => typeof n === 'string' && add(n, 500)); add(d.cls || '', 200); });
  data.companies.forEach(c => add(c.name, 300));
  data.countries.forEach(c => add(c, 800));
  Object.keys(COUNTRY_ALIASES).forEach(c => add(c, 800));
  Object.keys(REGIONS).forEach(c => add(c, 800));
  add(`recruiting enrolling completed terminated withdrawn suspended active ongoing upcoming planned industry academic university hospital
    commercial phase compare latest newest recent recently oldest earliest largest biggest smallest ending finishing breakdown
    pcos polycystic endometriosis infertility male azoospermia oligospermia responders implantation miscarriage frozen embryo luteal
    ovulation induction insemination hyperstimulation donation endometrium fertility preservation unexplained fibroids adenomyosis
    endometritis premature ovarian insufficiency hypogonadism icsi ivf gonadotropin gonadotropins antagonist antagonists agonist agonists
    aromatase progestogen estrogen androgen supplement supplements vitamin antioxidant growth hormone observational interventional
    results published participants enrolment enrollment sponsors countries registry registries excluding except outside`, 600);
  Object.keys(CONCEPTS).forEach(c => add(c, 400));
  data.trials.forEach(t => add(`${t.title} ${(t.conditions || []).join(' ')}`, 1));
  const v = { known: new Set(ranked.keys()), ranked };
  vocabCache = { key: data, v };
  return v;
}

/** Correct misspelt words against the vocabulary. Words already known, stop words and numbers are kept. */
function correct(q: string, data: AskData): { text: string; corrections: Array<{ from: string; to: string }> } {
  const { known, ranked } = vocabulary(data);
  const corrections: Array<{ from: string; to: string }> = [];
  const text = q.replace(/[a-z][a-z-]{3,}/g, w => {
    if (STOP.has(w) || NUM_WORDS[w] || /^(nct|isrctn|actrn|irct)/.test(w)) return w;
    // A word seen only in a trial title or two may itself be a typo there: still prefer a close drug, place or condition name.
    const rare = known.has(w) && (ranked.get(w) || 0) < 3;
    if (known.has(w) && !rare) return w;
    if (!rare && w.endsWith('s') && known.has(w.slice(0, -1))) return w;
    const max = w.length >= 8 ? 2 : 1;
    let best = '', bestD = max + 1, bestW = -1;
    for (const [cand, weight] of ranked) {
      if (cand === w || (rare && weight < 100)) continue;
      if (Math.abs(cand.length - w.length) > max || cand[0] !== w[0] && max === 1 && cand.length < 6) continue;
      const d = editDistance(w, cand, max);
      if (d < bestD || (d === bestD && weight > bestW)) { best = cand; bestD = d; bestW = weight; }
    }
    if (best && bestD <= max && (bestW >= 3 || bestD === 1) && (!rare || bestD <= (w.length >= 8 ? 2 : 1))) { corrections.push({ from: w, to: best }); return best; }
    return w;
  });
  return { text, corrections };
}

/** Everyday wording → the tracker's terms. */
const PHRASES: Array<[RegExp, string]> = [
  [/\bpolycystic ovar(y|ian) (syndrome|disease)\b/g, 'pcos'],
  [/\bin[- ]?vitro fertili[sz]ation\b|\btest[- ]tube bab(y|ies)\b|\bassisted reproduction\b/g, 'ivf'],
  [/\bintra[- ]?cytoplasmic sperm injection\b/g, 'icsi'],
  [/\b(egg|oocyte)s? (freezing|vitrification|cryopreservation)\b|\bfreezing (eggs|oocytes)\b|\bfertility preservation\b/g, 'fertility preservation'],
  [/\b(low|poor|bad) sperm( count| quality| motility)?\b|\binfertile (men|males?)\b|\bmen'?s (fertility|infertility)\b|\bmale fertility\b|\bmale (patients|partners)\b|\bin men\b|\bfor men\b/g, 'male infertility'],
  [/\b(miscarriages|pregnancy losses|losing pregnanc(y|ies)|recurrent abortions?)\b/g, 'miscarriage'],
  [/\b(womb|uterine) lining\b/g, 'endometrium'],
  [/\bthin (endometrium|lining)\b/g, 'thin endometrium'],
  [/\bfailed (ivf( cycles?)?|implantation|embryo transfers?)\b|\brepeated implantation failure\b/g, 'implantation failure'],
  [/\b(egg|oocyte) donors?\b|\bdonor (eggs?|oocytes?)\b/g, 'oocyte donation'],
  [/\bfrozen (embryo )?transfers?\b|\bfrozen embryos?\b/g, 'frozen embryo'],
  [/\b(poor|low|reduced|diminished) (ovarian )?reserve\b|\blow amh\b|\bpoor responders?\b|\bpoor response\b/g, 'diminished ovarian reserve'],
  [/\bearly menopause\b/g, 'premature ovarian insufficiency'],
  [/\b(looking for|accepting|seeking|need|needs|enrolling|recruiting) (new )?(patients|participants|volunteers|women|men|people|subjects)\b|\bopen (for|to) (enrol\w*|recruit\w*|patients)\b|\bcan (i|we|someone|patients) (join|enrol\w*|participate|take part)\b|\bstill recruiting\b|\bcurrently enrolling\b|\bopen trials?\b/g, ' recruiting '],
  [/\bwho (is|are)( currently)? running\b/g, ' who runs '], [/\b(still|currently|now) running\b/g, ' ongoing '], [/\brunning (trials|studies)\b/g, 'ongoing $1'], [/\b(trials|studies) (that are |which are )?(still )?running\b/g, '$1 ongoing'],
  [/\b(cancelled|canceled|discontinued|abandoned|stopped( early)?|halted|ended early)\b/g, 'terminated'],
  [/\b(finished|concluded|complete)\b/g, 'completed'],
  [/\bfirst[- ]in[- ]human\b/g, 'phase 1'], [/\bpivotal\b|\bconfirmatory\b/g, 'phase 3'], [/\bpost[- ]?marketing\b|\bpost[- ]approval\b/g, 'phase 4'],
  [/\bphase (one|two|three|four)\b/g, ''], // replaced below with digits
  [/\bbig pharma\b|\b(drug|pharmaceutical|pharma|biotech) (companies|company|firms?)\b|\bcorporate\b|\bcommercially sponsored\b/g, 'industry'],
  [/\bpublicly funded\b|\binvestigator[- ]initiated\b/g, 'academic'],
  [/\bnumber of\b|\bcount of\b|\btotal (number )?of\b|\bhow much\b/g, ' how many '],
  [/\bversus\b|\bvs\.?(?=\s)|\bcompared? (to|with)\b|\bagainst\b/g, ' vs '],
  [/\bbreak(ing)? ?down\b|\bsplit\b|\bdistribution\b|\bgrouped\b|\bspread\b/g, ' by '],
  [/\bnon[- ]?interventional\b/g, 'observational'],
];

// ---------------------------------------------------------------------------------------------------------
// Parsing
// ---------------------------------------------------------------------------------------------------------
export function parseQuestion(question: string, data: AskData): Parsed {
  let q0 = ` ${question.toLowerCase().replace(/[’']/g, "'").replace(/[?!]/g, ' ').replace(/\s+/g, ' ')} `;
  const followUp = FOLLOW_UP.test(q0);
  q0 = q0.replace(/\bphase (one|two|three|four)\b/g, (_, n) => `phase ${NUM_WORDS[n]}`)
    .replace(/\b(one|two|three|four|five|six|seven|eight|nine|ten|twenty|fifty|hundred|thousand)\b/g, n => NUM_WORDS[n]);
  // Trial IDs first (before spelling correction touches them)
  const lookup = [...new Set((q0.match(/\b(nct\d{8}|\d{4}-\d{6}-\d{2}(-\d{2})?|isrctn\d{6,}|actrn\d{12,}|irct\w{6,})\b/g) || []).map(s => s.toUpperCase()))];
  q0 = q0.replace(/\b(nct\d{8}|\d{4}-\d{6}-\d{2}(-\d{2})?|isrctn\d{6,}|actrn\d{12,}|irct\w{6,})\b/g, ' ');

  const { text: corrected, corrections } = correct(q0, data);
  let q = corrected;
  for (const [re, to] of PHRASES) q = q.replace(re, m => to ? ` ${to} ` : m);
  q = ` ${q.replace(/\s+/g, ' ').trim()} `;
  let rest = q;
  const take = (re: RegExp) => { rest = rest.replace(re, ' '); };
  const filters: Filter[] = [];
  const NEG = /\b(not|no|excluding|exclude|except|outside(?: of)?|other than|without|apart from|besides|non)[-\s]+(?:in\s+|the\s+|from\s+)?$/;
  const negBefore = (idx: number) => NEG.test(rest.slice(Math.max(0, idx - 30), idx));
  /** Is the first match of re preceded by "not / except / outside …"? */
  const negatedAt = (re: RegExp) => { const m = rest.match(re); return !!m && m.index !== undefined && negBefore(m.index); };
  rest = rest.replace(/\bmost active\b/g, ' top ');

  // Drugs (name, other names, brands), longest names first so "follitropin delta" beats "follitropin"
  const drugNames: Array<[string, Drug]> = [];
  data.drugs.filter(d => !d.generic).forEach(d => {
    const names = [d.name, ...((d.auto?.alias?.value as string[] | undefined) || []), ...((d.auto?.brand_name?.value as string[] | undefined) || [])];
    names.filter(n => typeof n === 'string' && n.length >= 4).forEach(n => drugNames.push([n.toLowerCase(), d]));
  });
  drugNames.sort((a, b) => b[0].length - a[0].length);
  const foundDrugs = new Map<string, Drug>();
  for (const [n, d] of drugNames) if (word(n).test(rest)) { foundDrugs.set(d.id, d); take(new RegExp(esc(n), 'g')); }
  // Drug classes
  const classes: Array<{ label: string; ids: string[] }> = [];
  for (const [re, label, inDrug] of CLASS_WORDS) if (re.test(rest)) {
    const ids = data.drugs.filter(d => inDrug.test(`${d.name} ${d.cls} ${String(d.auto?.therapy_class?.value || '')} ${String(d.auto?.therapy_subclass?.value || '')} ${String(d.auto?.moa?.value || '')}`)).map(d => d.id);
    if (ids.length) { classes.push({ label, ids }); take(new RegExp(re.source, 'g')); }
  }
  // Companies (several allowed)
  const foundCompanies: Company[] = [];
  const comps = data.companies.filter(c => c.name.length >= 4).sort((a, b) => b.name.length - a.name.length);
  for (const c of comps) {
    const short = c.name.toLowerCase().replace(/\b(pharmaceuticals?|pharma|inc|ltd|limited|gmbh|ag|s\.?a\.?|a\/s|plc|llc|co|corp|corporation|group|holdings?)\b\.?,?/g, '').replace(/\s+/g, ' ').trim();
    const names = [...new Set([c.name.toLowerCase(), short, ...(c.spellings || []).map(s => s.toLowerCase())])].filter(n => n.length >= 4);
    const hit = names.find(n => word(n).test(rest));
    if (hit) { foundCompanies.push(c); names.forEach(n => take(new RegExp(esc(n), 'g'))); }
    if (foundCompanies.length >= 4) break;
  }
  // Countries and regions (with "except …")
  const inCountries = new Set<string>(); const outCountries = new Set<string>(); let regionLabel = '';
  const placeHit = (name: string, list: string[]) => {
    const re = word(name);
    if (!re.test(rest)) return;
    const m = rest.match(new RegExp(`(^|[^a-z0-9])${esc(name)}(?=[^a-z0-9]|$)`));
    const neg = !!m && m.index !== undefined && negBefore(m.index + m[1].length);
    list.forEach(c => (neg ? outCountries : inCountries).add(c));
    take(new RegExp(`(?:(?:not|no|excluding|exclude|except|outside(?: of)?|other than|without|apart from|besides)\\s+(?:in\\s+|the\\s+|from\\s+)?)?${esc(name)}`, 'g'));
  };
  Object.entries(REGIONS).forEach(([r, list]) => { if (word(r).test(rest)) { regionLabel = r; placeHit(r, list.filter(c => data.countries.includes(c))); } });
  [...data.countries].sort((a, b) => b.length - a.length).forEach(c => { if (c.length >= 4) placeHit(c.toLowerCase(), [c]); });
  Object.entries(COUNTRY_ALIASES).sort((a, b) => b[0].length - a[0].length).forEach(([a, c]) => { if (data.countries.includes(c)) placeHit(a, [c]); });
  if (inCountries.size) {
    const list = [...inCountries];
    filters.push({ kind: 'country', label: regionLabel && list.length > 3 ? regionLabel.replace(/\b\w/g, x => x.toUpperCase()) : list.join(' or '), test: t => t.country_names.some(c => list.includes(c)) });
  }
  if (outCountries.size) {
    const list = [...outCountries];
    filters.push({ kind: 'country', label: `not ${list.length > 3 && regionLabel ? regionLabel : list.join(' or ')}`, test: t => !t.country_names.some(c => list.includes(c)) });
  }
  // Phase
  const ph = new Set<string>();
  for (const m of rest.matchAll(/phase\s*(iv|i{1,3}|[1-4])(?:\s*(?:\/|-|and|or|to)\s*(iv|i{1,3}|[1-4]))?\b/g)) {
    [m[1], m[2]].filter(Boolean).forEach(x => ph.add(({ i: '1', ii: '2', iii: '3', iv: '4' } as Record<string, string>)[x] || x));
  }
  if (ph.size) {
    const list = [...ph].sort();
    filters.push({ kind: 'phase', label: `Phase ${list.join(' or ')}`, test: t => t.phase.some(p => list.some(n => p.includes(n))) });
    take(/phase\s*(iv|i{1,3}|[1-4])(?:\s*(?:\/|-|and|or|to)\s*(iv|i{1,3}|[1-4]))?\b/g);
  } else if (/\blate[- ]stage\b|\badvanced[- ]stage\b/.test(rest)) {
    filters.push({ kind: 'phase', label: 'Phase 3 or 4', test: t => t.phase.some(p => /[34]/.test(p)) }); take(/(late|advanced)[- ]stage/g);
  } else if (/\bearly[- ]stage\b|\bearly[- ]phase\b/.test(rest)) {
    filters.push({ kind: 'phase', label: 'Phase 1 or 2', test: t => t.phase.some(p => /[12]/.test(p)) }); take(/early[- ](stage|phase)/g);
  }
  // Status
  for (const [re, label, codes] of STATUS) if (re.test(rest)) {
    const neg = negatedAt(re);
    filters.push({ kind: 'status', label: neg ? `not ${label.toLowerCase()}` : label, test: t => codes.includes(t.status) !== neg });
    take(new RegExp(`(?:(?:not|no)\\s+)?(?:${re.source})`, 'g')); break;
  }
  // Sponsor type
  if (/\b(industry|commercial|pharma)\b/.test(rest)) { const neg = negatedAt(/\b(industry|commercial|pharma)\b/); filters.push({ kind: 'sponsor', label: neg ? 'Academic / hospital sponsors' : 'Industry sponsors', test: t => (sponsorGroup(t.sponsor_type) === 'industry') !== neg }); take(/\b(non[- ]?|not\s+)?(industry|commercial|pharma)\b/g); }
  else if (/\b(academic|investigator|government|public|universit(y|ies)|hospitals?)\b/.test(rest)) { filters.push({ kind: 'sponsor', label: 'Academic / hospital sponsors', test: t => sponsorGroup(t.sponsor_type) !== 'industry' }); take(/\b(academic|investigator|government|public|universit(y|ies)|hospitals?)\b/g); }
  // Conditions (several allowed; "PCOS or endometriosis" means either)
  const conds: Array<{ label: string; re: RegExp }> = [];
  for (const [re, label, inTrial] of CONDITIONS) if (re.test(rest)) { conds.push({ label, re: inTrial }); take(new RegExp(re.source, 'g')); }
  if (conds.length) filters.push({ kind: 'condition', label: conds.map(c => c.label).join(' or '), test: t => conds.some(c => c.re.test(`${t.title} ${t.conditions.join(' ')}`)) });
  // Registry
  for (const [re, reg] of REGISTRIES) if (re.test(rest)) { filters.push({ kind: 'registry', label: reg, test: t => registrationsOf(t).some(r => r.registry === reg) }); take(new RegExp(re.source, 'g')); }
  // Study type
  if (/\bobservational\b/.test(rest)) { filters.push({ kind: 'type', label: 'Observational', test: t => /observ/i.test(t.study_type) }); take(/\bobservational\b/g); }
  else if (/\binterventional\b/.test(rest)) { filters.push({ kind: 'type', label: 'Interventional', test: t => !/observ/i.test(t.study_type) }); take(/\binterventional\b/g); }
  // Dates: which date is meant?
  const dateField: 'start_date' | 'completion_date' | 'first_posted' | 'last_updated' =
    /\b(end|ends|ending|finish\w*|complet\w*|due|close|closing|conclude\w*|readout|read out)\b/.test(rest) ? 'completion_date'
      : /\b(registered|posted|added|listed|published|submitted|new)\b/.test(rest) ? 'first_posted'
        : /\b(updated|changed|modified|amended)\b/.test(rest) ? 'last_updated' : 'start_date';
  const dateWord = { start_date: 'Started', completion_date: 'Ending', first_posted: 'Registered', last_updated: 'Updated' }[dateField];
  const dateOf = (t: Trial) => (dateField === 'start_date' ? startOf(t) : t[dateField]) || '';
  const inRange = (a: string, b: string) => (t: Trial) => { const v = dateOf(t) as string; return !!v && v >= a && v <= b; };
  const now = today(); const y = +now.slice(0, 4);
  const between = rest.match(/\b(?:from|between)\s+(20\d{2})\s+(?:to|and|-|until|till)\s+(20\d{2})\b/);
  const since = rest.match(/\b(?:since|after|from)\s+(20\d{2})\b/);
  const before = rest.match(/\b(?:before|until|by|prior to)\s+(20\d{2})\b/);
  const inYear = rest.match(/\b(?:in|during|of|for)\s+(20\d{2})\b/) || rest.match(/(?:^|\s)(20\d{2})(?:\s|$)/);
  const lastN = rest.match(/\b(?:last|past|previous)\s+(\d+)\s+(day|week|month|year)s?\b/);
  const nextN = rest.match(/\b(?:next|coming)\s+(\d+)\s+(day|week|month|year)s?\b/);
  const months = (n: number, unit: string) => unit === 'year' ? n * 12 : unit === 'month' ? n : unit === 'week' ? n / 4.35 : n / 30;
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  const shift = (m: number) => { const d = new Date(now + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + Math.round(m * 30.44)); return iso(d); };
  if (between) { const [a, b] = [between[1], between[2]]; filters.push({ kind: 'date', label: `${dateWord} ${a}–${b}`, test: inRange(`${a}-01-01`, `${b}-12-31`) }); }
  else if (since) { const a = since[1]; filters.push({ kind: 'date', label: `${dateWord} ${a} or later`, test: inRange(`${a}-01-01`, '9999') }); }
  else if (before) { const a = before[1]; filters.push({ kind: 'date', label: `${dateWord} before ${a}`, test: inRange('0000', `${+a - 1}-12-31`) }); }
  else if (lastN) { const a = shift(-months(+lastN[1], lastN[2])); filters.push({ kind: 'date', label: `${dateWord} in the last ${lastN[1]} ${lastN[2]}${+lastN[1] > 1 ? 's' : ''}`, test: inRange(a, now) }); }
  else if (nextN) { const b = shift(months(+nextN[1], nextN[2])); filters.push({ kind: 'date', label: `${dateWord} in the next ${nextN[1]} ${nextN[2]}${+nextN[1] > 1 ? 's' : ''}`, test: inRange(now, b) }); }
  else if (/\bthis year\b/.test(rest)) filters.push({ kind: 'date', label: `${dateWord} in ${y}`, test: inRange(`${y}-01-01`, `${y}-12-31`) });
  else if (/\blast year\b/.test(rest)) filters.push({ kind: 'date', label: `${dateWord} in ${y - 1}`, test: inRange(`${y - 1}-01-01`, `${y - 1}-12-31`) });
  else if (/\bnext year\b/.test(rest)) filters.push({ kind: 'date', label: `${dateWord} in ${y + 1}`, test: inRange(`${y + 1}-01-01`, `${y + 1}-12-31`) });
  else if (/\bthis month\b/.test(rest)) filters.push({ kind: 'date', label: `${dateWord} this month`, test: inRange(now.slice(0, 7) + '-01', now.slice(0, 7) + '-31') });
  else if (/\b(soon|shortly|upcoming)\b/.test(rest) && dateField === 'completion_date') filters.push({ kind: 'date', label: 'Ending in the next 6 months', test: inRange(now, addMonths(now, 6)) });
  else if (/\b(recent|recently|lately|new|newly)\b/.test(rest) && !/\b(latest|newest|most recent)\b/.test(rest)) filters.push({ kind: 'date', label: `${dateWord} in the last 12 months`, test: inRange(addMonths(now, -12), now) });
  else if (inYear) { const a = inYear[1]; filters.push({ kind: 'date', label: `${dateWord} in ${a}`, test: inRange(`${a}-01-01`, `${a}-12-31`) }); }
  take(/\b(?:from|between)\s+20\d{2}\s+(?:to|and|-|until|till)\s+20\d{2}\b|\b(?:since|after|from|before|until|by|prior to|in|during|of|for)\s+20\d{2}\b|(?:^|\s)20\d{2}(?=\s|$)|\b(last|past|previous|next|coming)\s+\d+\s+(day|week|month|year)s?\b|\b(this|last|next) (year|month)\b|\b(soon|shortly|recent|recently|lately|newly)\b|\b(end|ends|ending|finish\w*|complet\w*|due|close|closing|conclude\w*|readout|read out|registered|posted|added|listed|submitted|updated|changed|modified|amended)\b/g);
  // Size or age ("more than 500 patients", "women under 35", "aged over 40")
  const PEOPLE = '(patients|participants|subjects|women|men|people|couples|volunteers)';
  const numRe = (cue: string) => new RegExp(`\\b(?:${cue})\\s*(\\d[\\d,]*)(\\s*(?:years?|yrs?|y\\.?o\\.?|-year-olds?|years? old))?(\\s*${PEOPLE})?`);
  const MORE = 'more than|over|above|at least|greater than|older than|aged over|aged above|>=?', LESS = 'fewer than|less than|under|below|at most|younger than|aged under|aged below|<=?';
  const sizeOrAge = (m: RegExpMatchArray | null, dir: 'more' | 'less') => {
    if (!m) return;
    const n = +m[1].replace(/,/g, '');
    const ageCue = !!m[2] || /older|younger|aged/.test(m[0]) || (!m[3] && n <= 60) || new RegExp(`\\b(women|men|aged|age|ages)\\s+(${dir === 'more' ? MORE : LESS})\\s*${n}\\b`).test(rest) && !m[3];
    if (ageCue) {
      filters.push(dir === 'less'
        ? { kind: 'age', label: `Open to people under ${n}`, test: t => { const a = agesOf(t); return !a || a.min === null || a.min < n; } }
        : { kind: 'age', label: `Open to people over ${n}`, test: t => { const a = agesOf(t); return !a || a.max === null || a.max > n; } });
    } else {
      filters.push(dir === 'more'
        ? { kind: 'size', label: `More than ${n} participants`, test: t => (enrollmentOf(t) || 0) > n }
        : { kind: 'size', label: `Fewer than ${n} participants`, test: t => { const e = enrollmentOf(t); return e !== null && e < n; } });
    }
    take(new RegExp(esc(m[0]), 'g'));
  };
  sizeOrAge(rest.match(numRe(MORE)), 'more');
  sizeOrAge(rest.match(numRe(LESS)), 'less');
  const plus = rest.match(/\b(?:aged\s+)?(\d{2})\+|\b(\d{2})\s*(?:years? (?:and|or) (?:older|over|above))/);
  if (plus) { const n = +(plus[1] || plus[2]); filters.push({ kind: 'age', label: `Open to people over ${n}`, test: t => { const a = agesOf(t); return !a || a.max === null || a.max >= n; } }); take(new RegExp(esc(plus[0]), 'g')); }
  // Results
  if (/\b(with|have|has|posted|published|any) results\b|\bresults (posted|published|available|out)\b|\breported results\b/.test(rest)) { filters.push({ kind: 'results', label: 'Results posted', test: t => Boolean(t.raw?.hasResults || t.raw?.results_posted) }); take(/\b(with|have|has|posted|published|any) results\b|\bresults (posted|published|available|out)\b|\breported results\b/g); }

  // Drug and company filters (or comparison)
  const wantsCompare = /\bvs\b|\bcompar\w*|\bdifference between\b|\bwhich (is|has) more\b/.test(q);
  let compare: Compare | null = null;
  const drugList = [...foundDrugs.values()];
  if (wantsCompare && drugList.length + classes.length >= 2) {
    compare = { kind: 'drug', items: [...drugList.map(d => ({ label: d.name, test: (t: Trial) => (t.drug_ids || []).includes(d.id) })), ...classes.map(c => ({ label: c.label, test: (t: Trial) => (t.drug_ids || []).some(id => c.ids.includes(id)) }))] };
  } else if (wantsCompare && foundCompanies.length >= 2) {
    compare = { kind: 'company', items: foundCompanies.map(c => ({ label: c.name, test: (t: Trial) => t.company_id === c.id })) };
  } else if (wantsCompare && inCountries.size >= 2 && !regionLabel) {
    compare = { kind: 'country', items: [...inCountries].map(c => ({ label: c, test: (t: Trial) => t.country_names.includes(c) })) };
    const i = filters.findIndex(f => f.kind === 'country'); if (i >= 0) filters.splice(i, 1);
  }
  if (!compare || compare.kind !== 'drug') {
    if (drugList.length) { const ids = drugList.map(d => d.id); filters.unshift({ kind: 'drug', label: drugList.map(d => d.name).join(' or '), test: t => (t.drug_ids || []).some(id => ids.includes(id)) }); }
    classes.forEach(c => filters.unshift({ kind: 'class', label: c.label, test: t => (t.drug_ids || []).some(id => c.ids.includes(id)) }));
  }
  if ((!compare || compare.kind !== 'company') && foundCompanies.length) {
    const ids = foundCompanies.map(c => c.id);
    filters.unshift({ kind: 'company', label: foundCompanies.map(c => c.name).join(' or '), test: t => !!t.company_id && ids.includes(t.company_id) });
  }

  // What kind of answer
  const GROUPS: Array<[RegExp, GroupBy]> = [
    [/\b(by|per|each|across|which|what|most common|top \d*|leading) (phase|phases|stage|stages)\b(?!\s*(\d|iv|i{1,3})\b)/, 'phase'],
    [/\b(by|per|each|which|what) (status|statuses|stage of recruitment)\b/, 'status'],
    [/\b(by|per|each) (sponsor|company|companies|sponsors|organi[sz]ation|firm)\b|\b(which|what|top \d*|leading|biggest|main|most active|key) (companies|sponsors|organi[sz]ations|firms|players|company|sponsor)\b|\bwho (runs|sponsors|is running|are running|funds|leads|is sponsoring|are sponsoring|does|has the most)\b/, 'sponsor'],
    [/\b(by|per|each|across) (country|countries|location|locations|region)\b|\b(which|what|top \d*) (countries|country|locations)\b|\bwhere\b/, 'country'],
    [/\b(by|per|each) (drug|drugs|medicine|treatment|class)\b|\b(which|what|top \d*|most (common|studied|tested|popular)) (drugs|drug|medicines|medicine|treatments|treatment|medications|interventions)\b/, 'drug'],
    [/\b(by|per|each) (drug )?class\b|\b(which|what) (drug )?classes\b/, 'class'],
    [/\b(by|per|each) (year|years)\b|\bover time\b|\btrend\b|\bover the years\b|\b(which|what) years?\b|\bwhen did\b/, 'year'],
    [/\b(by|per) registr\w*|\b(which|what) registr\w*/, 'registry'],
    [/\b(by|per|each) (condition|conditions|indication|indications|disease)\b|\b(which|what|top \d*|most common) (conditions|condition|indications|diseases|areas)\b/, 'condition'],
  ];
  const groupBy = GROUPS.find(([re]) => re.test(q))?.[1] || null;
  const wantsCount = /\bhow many\b|\bcount\b|\bnumber\b|\bhow much\b/.test(q);
  const sort: SortKey | null = /\b(recently updated|latest updates?|last updated|recent (updates|changes)|latest changes)\b/.test(q) ? 'updated'
    : /\b(latest|newest|most recent|recently started|last started)\b/.test(q) ? 'newest'
    : /\b(oldest|earliest|first started)\b/.test(q) ? 'oldest'
      : /\b(largest|biggest|most (patients|participants|people|women)|highest enrol\w*)\b/.test(q) ? 'largest'
        : /\b(smallest|fewest (patients|participants))\b/.test(q) ? 'smallest'
          : /\b(ending soon|finishing soon|end(ing)? next|due to (end|finish|complete)|closest to (completion|finishing)|nearest completion)\b/.test(q) ? 'ending'
            : null;
  const lim = q.match(/\b(?:top|first|latest|newest|largest|biggest|last|show|list|give me)\s+(\d{1,3})\b/) || q.match(/\b(\d{1,3})\s+(?:latest|newest|largest|biggest|oldest|recent|top)\b/);
  const limit = lim ? Math.min(100, +lim[1]) : null;

  // Leftover words → text matching against the trials, with related terms
  const { known } = vocabulary(data);
  const leftovers = [...new Set(rest.replace(/[^a-z0-9 -]/g, ' ').split(/\s+/).filter(w => w.length > 2 && !STOP.has(w) && !/^\d+$/.test(w)
    && !/^(vs|by|latest|newest|recent|oldest|earliest|largest|biggest|smallest|fewest|ending|finishing|soon|top|most|common|studied|popular|leading|main|key|active|players|trend|time|stage|status|statuses|registry|registries|condition|conditions|indication|indications|disease|diseases|areas|organisation|organization|organisations|organizations|location|locations|region|class|classes|first|last|next|this|month|months|week|weeks|day|days|compare|compared|comparison|difference|better|more|than|interventions|enrol\w*|enroll\w*|each|across|year|years|stage|stages|which|what|who|where|when|how)$/.test(w)))];
  const text: string[] = []; const unknown: string[] = [];
  leftovers.forEach(w => {
    const terms = termsFor(w);
    const appears = data.trials.length ? data.trials.some(t => terms.some(term => hasTerm(trialText(t), term))) : known.has(w);
    (appears ? text : unknown).push(w);
  });

  return { filters, groupBy, wantsCount, sort, limit, compare, lookup, text, corrections, unknown, followUp };
}

/** A follow-up ("and in India?", "only phase 3", "what about completed ones?") keeps the earlier question's
 *  filters, replacing any of the same kind. */
export function mergeFollowUp(prev: Parsed, next: Parsed): Parsed {
  const kinds = new Set(next.filters.map(f => f.kind));
  return {
    ...next,
    filters: [...prev.filters.filter(f => !kinds.has(f.kind)), ...next.filters],
    groupBy: next.groupBy ?? prev.groupBy,
    wantsCount: next.wantsCount || (prev.wantsCount && !next.groupBy && !next.sort),
    sort: next.sort ?? prev.sort,
    limit: next.limit ?? prev.limit,
    compare: next.compare ?? prev.compare,
    text: next.text.length ? next.text : prev.text,
    lookup: next.lookup.length ? next.lookup : [],
  };
}

// ---------------------------------------------------------------------------------------------------------
// Answering
// ---------------------------------------------------------------------------------------------------------
/** How well a trial matches the free words (0 = not at all). */
export function textScore(t: Trial, words: string[]): number {
  if (!words.length) return 1;
  const title = ` ${t.title.toLowerCase()} `; const all = trialText(t);
  let score = 0, hit = 0;
  for (const w of words) {
    const terms = termsFor(w);
    const inTitle = terms.some(term => hasTerm(title, term)); const inAll = inTitle || terms.some(term => hasTerm(all, term));
    if (inAll) { hit++; score += inTitle ? 3 : 1; }
  }
  const need = words.length <= 2 ? words.length : Math.ceil(words.length * 0.6);
  return hit >= need ? score + hit * 2 : 0;
}

export function findTrials(parsed: Parsed, trials: Trial[], useText = true): Trial[] {
  if (parsed.lookup.length) {
    return trials.filter(t => parsed.lookup.some(id => t.registry_id.toUpperCase() === id || registrationsOf(t).some(r => r.id.toUpperCase() === id)));
  }
  let rows = trials.filter(t => parsed.filters.every(f => f.test(t)));
  if (parsed.compare) rows = rows.filter(t => parsed.compare!.items.some(i => i.test(t)));
  if (useText && parsed.text.length) {
    const scored = rows.map(t => [t, textScore(t, parsed.text)] as const).filter(([, s]) => s > 0);
    rows = scored.sort((a, b) => b[1] - a[1]).map(([t]) => t);
  }
  return sortTrials(rows, parsed.sort);
}

export function sortTrials(rows: Trial[], sort: SortKey | null): Trial[] {
  if (!sort) return rows;
  const now = today();
  const by = (f: (t: Trial) => string | number | null | undefined, desc: boolean) => [...rows].filter(t => f(t) !== null && f(t) !== undefined && f(t) !== '')
    .sort((a, b) => { const x = f(a)!, y = f(b)!; return (x < y ? -1 : x > y ? 1 : 0) * (desc ? -1 : 1); });
  switch (sort) {
    case 'newest': return by(t => { const s = startOf(t); return s && s <= addMonths(now, 1) ? s : t.first_posted; }, true);
    case 'oldest': return by(t => startOf(t), false);
    case 'largest': return by(enrollmentOf, true);
    case 'smallest': return by(enrollmentOf, false);
    case 'ending': return by(t => t.completion_date && t.completion_date >= now ? t.completion_date : null, false);
    case 'updated': return by(t => t.last_updated, true);
  }
}

export function groupKey(t: Trial, by: GroupBy, ctx: { drugName: (id: string) => string; drugClass: (id: string) => string }): string[] {
  switch (by) {
    case 'phase': return t.phase.length ? t.phase : ['Not stated'];
    case 'status': return [t.status || 'UNKNOWN'];
    case 'sponsor': return [t.sponsor || 'Unknown'];
    case 'country': return t.country_names.length ? t.country_names : ['Not stated'];
    case 'drug': return (t.drug_ids || []).map(ctx.drugName);
    case 'class': return [...new Set((t.drug_ids || []).map(ctx.drugClass).filter(Boolean))];
    case 'year': { const s = startOf(t); return [s ? s.slice(0, 4) : 'Not stated']; }
    case 'registry': return registrationsOf(t).map(r => r.registry);
    case 'condition': { const s = `${t.title} ${t.conditions.join(' ')}`; const hits = CONDITIONS.filter(([, , re]) => re.test(s)).map(([, l]) => l); return hits.length ? hits : ['Other infertility']; }
  }
}

const ACTIVE = ['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION', 'ACTIVE_NOT_RECRUITING', 'ONGOING'];
const RECRUITING = ['RECRUITING', 'NOT_YET_RECRUITING', 'ENROLLING_BY_INVITATION'];
const plural = (n: number, s = 'trial') => `${n.toLocaleString('en-IN')} ${s}${n === 1 ? '' : 's'}`;
const listOf = (xs: string[]) => xs.length <= 1 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`;
function topCounts(rows: Trial[], f: (t: Trial) => string[]): Array<[string, number]> {
  const c = new Map<string, number>();
  rows.forEach(t => new Set(f(t)).forEach(k => k && c.set(k, (c.get(k) || 0) + 1)));
  return [...c.entries()].sort((a, b) => b[1] - a[1]);
}
const STATUS_WORDS: Record<string, string> = { RECRUITING: 'recruiting', NOT_YET_RECRUITING: 'not yet recruiting', ENROLLING_BY_INVITATION: 'enrolling by invitation', ACTIVE_NOT_RECRUITING: 'active but no longer recruiting', COMPLETED: 'completed', TERMINATED: 'terminated', WITHDRAWN: 'withdrawn', SUSPENDED: 'suspended', ONGOING: 'ongoing', UNKNOWN: 'of unknown status' };
const phaseWords = (p: string[]) => { const n = [...new Set(p.map(x => (x.match(/\d/) || [])[0]).filter(Boolean))]; return n.length ? `Phase ${n.join('/')}` : p.includes('NA') ? 'non-phased' : ''; };

/** Describe what the filters mean, as words: pre = "recruiting Phase 3", post = " of letrozole in Egypt". */
export function describeFilters(p: Parsed): { pre: string; post: string } {
  const f = (k: string) => p.filters.filter(x => x.kind === k).map(x => x.label);
  const status = f('status')[0]; const phase = f('phase')[0]; const sponsor = f('sponsor')[0];
  const pre = [status ? status.toLowerCase().replace('active or recruiting', 'active') : '', sponsor ? (sponsor.startsWith('Industry') ? 'industry-sponsored' : 'academic') : '', phase || '', f('type')[0]?.toLowerCase() || ''].filter(Boolean).join(' ');
  let post = '';
  const drug = [...f('drug'), ...f('class')]; if (drug.length) post += ` of ${drug.join(' and ')}`;
  const cond = f('condition'); if (cond.length) post += ` for ${cond.join(' and ').replace(/\b(Poor|Implantation|Pregnancy|Frozen|Luteal|Ovulation|Oocyte|Thin|Fertility|Unexplained|Fibroids|Chronic|Premature|Male)\b/g, w => w.toLowerCase())}`;
  const comp = f('company'); if (comp.length) post += ` by ${comp.join(' and ')}`;
  f('country').forEach(c => { post += c.startsWith('not ') ? ` outside ${c.slice(4)}` : ` in ${c}`; });
  f('date').forEach(d => { post += ` (${d.toLowerCase()})`; });
  f('size').forEach(d => { post += ` with ${d.toLowerCase()}`; });
  f('age').forEach(d => { post += ` ${d.toLowerCase()}`; });
  f('registry').forEach(r => { post += ` on ${r}`; });
  f('results').forEach(() => { post += ' with results posted'; });
  if (p.text.length) post += ` mentioning ${p.text.map(w => `“${w}”`).join(', ')}`;
  return { pre, post };
}
const trialsPhrase = (p: Parsed, n: number) => { const { pre, post } = describeFilters(p); return `${n.toLocaleString('en-IN')} ${pre ? pre + ' ' : ''}trial${n === 1 ? '' : 's'}${post}`; };

export type Answer = { sentences: string[]; highlight?: Trial };
type AnswerCtx = { drugName: (id: string) => string; drugClass?: (id: string) => string; textDropped?: string[] };

/** Write the answer as a few plain sentences. */
export function writeAnswer(p: Parsed, rows: Trial[], ctx: AnswerCtx): Answer {
  const out: string[] = [];
  if (p.lookup.length) {
    if (!rows.length) return { sentences: [`${listOf(p.lookup)} is not among the tracked fertility drug trials. It may be outside the tracker's scope (fertility drug trials from 2015 onward) or not picked up yet.`] };
    rows.slice(0, 3).forEach(t => {
      const drugs = (t.drug_ids || []).map(ctx.drugName); const n = enrollmentOf(t);
      const sponsor = (t.sponsor || 'an unnamed sponsor').replace(/\.+$/, '');
      const bits = [`${t.registry_id} is ${/observ/i.test(t.study_type) ? 'an observational study' : `a ${phaseWords(t.phase) ? phaseWords(t.phase) + ' ' : ''}trial`}${drugs.length ? ` of ${listOf(drugs)}` : ''}, sponsored by ${sponsor}.`];
      bits.push(`It is ${STATUS_WORDS[t.status] || t.status.toLowerCase()}${startOf(t) ? `, started ${monthYear(startOf(t))}` : ''}${t.completion_date ? ` and is expected to finish ${monthYear(t.completion_date)}` : ''}.`);
      if (n || t.country_names.length) bits.push(`${n ? `It plans ${n.toLocaleString('en-IN')} participants` : 'It runs'}${t.country_names.length ? ` in ${listOf(t.country_names.slice(0, 4))}${t.country_names.length > 4 ? ` and ${t.country_names.length - 4} more countries` : ''}` : ''}.`);
      out.push(bits.join(' '));
    });
    return { sentences: out, highlight: rows[0] };
  }
  if (p.compare) {
    const parts = p.compare.items.map(i => {
      const r = rows.filter(i.test);
      return { label: i.label, n: r.length, rec: r.filter(t => RECRUITING.includes(t.status)).length, late: r.filter(t => t.phase.some(x => /[34]/.test(x))).length, ind: r.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length };
    });
    const { pre, post } = describeFilters(p);
    const scope = pre || post ? ` ${pre ? pre + ' ' : ''}trials${post}` : ' trials';
    const lead = [...parts].sort((a, b) => b.n - a.n);
    out.push(lead.length > 1 && lead[0].n !== lead[1].n ? `${lead[0].label} has more${scope}: ${lead[0].n.toLocaleString('en-IN')}, against ${listOf(lead.slice(1).map(x => `${x.n.toLocaleString('en-IN')} for ${x.label}`))}.` : `They have the same number of${scope}: ${lead[0]?.n ?? 0} each.`);
    parts.forEach(x => out.push(x.n ? `${x.label}: ${x.rec} recruiting, ${x.late} in Phase 3 or 4, ${Math.round(x.ind / x.n * 100)}% industry-sponsored.` : `${x.label} has no tracked trials${post ? ' matching this' : ''}.`));
    return { sentences: out };
  }
  if (!p.filters.length && !p.text.length && !p.groupBy && !p.sort && !p.wantsCount) {
    return { sentences: [`I couldn't link that to anything in the tracker${p.unknown.length ? ` (I don't recognise ${p.unknown.map(w => `“${w}”`).join(', ')})` : ''}. Try naming a drug, company, country, condition, phase, status, year or trial ID, for example “recruiting PCOS trials in Egypt”.`] };
  }
  if (!rows.length) return { sentences: [`No tracked trial matches: ${trialsPhrase(p, 0).replace(/^0 /, '')}.`] };
  const n = rows.length;
  if (p.sort && !p.groupBy) {
    const t = rows[0]; const e = enrollmentOf(t);
    const head = { newest: 'The newest', oldest: 'The oldest', largest: 'The largest', smallest: 'The smallest', ending: 'The next to finish', updated: 'The most recently updated' }[p.sort];
    const st = startOf(t);
    const detail = { newest: st ? `started ${monthYear(st)}` : `registered ${monthYear(t.first_posted)}`, oldest: `started ${monthYear(st)}`, largest: `${e?.toLocaleString('en-IN')} participants`, smallest: `${e?.toLocaleString('en-IN')} participants`, ending: `due to finish ${monthYear(t.completion_date)}`, updated: `updated ${monthYear(t.last_updated)}` }[p.sort];
    out.push(n === 1 ? `Only one trial matches: “${t.title}” (${t.registry_id}), ${detail}, sponsored by ${t.sponsor}.`
      : `${head} of the ${trialsPhrase(p, n)} is “${t.title}” (${t.registry_id}), ${detail}, sponsored by ${t.sponsor}.`);
    if (n > 1) out.push(`The list below is ordered ${({ newest: 'newest first', oldest: 'oldest first', largest: 'largest first', smallest: 'smallest first', ending: 'by finish date', updated: 'by last update' })[p.sort]}.`);
    return { sentences: out, highlight: t };
  }
  out.push(`${p.wantsCount ? 'There are' : 'I found'} ${trialsPhrase(p, n)}.`.replace(/^There are 1 /, 'There is 1 '));
  if (p.groupBy) {
    const groups = topCounts(rows, t => groupKey(t, p.groupBy!, { drugName: ctx.drugName, drugClass: ctx.drugClass || (() => '') })).filter(([k]) => !/^(Not stated|Unknown|UNKNOWN)$/.test(k));
    const label = (k: string) => p.groupBy === 'phase' ? (phaseWords([k]) || 'Not phased') : p.groupBy === 'status' ? STATUS_WORDS[k] || k : k;
    if (groups.length) {
      const [first, ...others] = groups;
      const cap = (x: string) => x.charAt(0).toUpperCase() + x.slice(1);
      out.push(`${cap(label(first[0]))} leads with ${plural(first[1])}${others.length ? `, followed by ${listOf(others.slice(0, 3).map(([k, v]) => `${label(k)} (${v})`))}` : ''}.`);
    }
    return { sentences: out };
  }
  // A few useful observations
  const rec = rows.filter(t => RECRUITING.includes(t.status)).length; const active = rows.filter(t => ACTIVE.includes(t.status)).length;
  if (!p.filters.some(f => f.kind === 'status') && n > 1) out.push(`${rec ? `${rec} ${rec === 1 ? 'is' : 'are'} recruiting or about to start` : 'None is recruiting'}${active > rec ? `, and ${active - rec} more ${active - rec === 1 ? 'is' : 'are'} still running` : ''}.`);
  const countries = topCounts(rows, t => t.country_names);
  if (!p.filters.some(f => f.kind === 'country' && !f.label.startsWith('not ')) && countries.length && n > 2 && countries[0][1] > 1) out.push(`The most trials are in ${countries[0][0]} (${countries[0][1]})${countries[1] ? `, then ${listOf(countries.slice(1, 3).map(([k, v]) => `${k} (${v})`))}` : ''}.`);
  const sponsors = topCounts(rows, t => [t.sponsor]);
  if (!p.filters.some(f => f.kind === 'company') && sponsors.length && sponsors[0][1] > 1) out.push(`${sponsors[0][0]} runs the most (${sponsors[0][1]}).`);
  const industry = rows.filter(t => sponsorGroup(t.sponsor_type) === 'industry').length;
  if (!p.filters.some(f => f.kind === 'sponsor') && n > 3) out.push(`${industry ? `${Math.round(industry / n * 100)}% are industry-sponsored` : 'All are run by universities, hospitals or other non-industry sponsors'}.`);
  const latest = sortTrials(rows, 'newest')[0];
  if (latest && n > 1 && startOf(latest)) out.push(`The most recent started ${monthYear(startOf(latest))} (${latest.registry_id}).`);
  if (ctx.textDropped?.length) out.push(`No trial also mentions ${ctx.textDropped.map(w => `“${w}”`).join(', ')}, so I left ${ctx.textDropped.length === 1 ? 'that word' : 'those words'} out.`);
  return { sentences: out };
}

/** For a question with no matches: what would match if one part were dropped. */
export function relaxations(p: Parsed, trials: Trial[]): Array<{ drop: Filter; count: number }> {
  return p.filters.map(drop => ({ drop, count: trials.filter(t => p.filters.every(f => f === drop || f.test(t))).length }))
    .filter(x => x.count > 0).sort((a, b) => b.count - a.count).slice(0, 3);
}

export const EXAMPLES = [
  'How many Phase 3 letrozole trials are recruiting?',
  'Which companies run the most gonadotropin trials?',
  'Letrozole vs clomiphene',
  'Newest PCOS trials in Egypt',
  'Trials for women with low ovarian reserve looking for volunteers',
  'Largest industry trials ending next year',
  'Endometriosis trials in Europe except Italy',
  'NCT06986031',
];
