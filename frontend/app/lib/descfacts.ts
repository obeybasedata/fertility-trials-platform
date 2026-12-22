/**
 * The trial facts in a ClinicalTrials.gov summary and detailed description, sorted to the part of the trial
 * page where they belong. Disease background and earlier studies are left out; so is anything the arms,
 * interventions or outcome measures already say.
 *
 *   objective   → Outcomes ("Study objective")
 *   design      → Arms & design ("From the study description": design, run-in, treatment, dosing, monitoring)
 *   population  → Eligibility ("Who is enrolled")
 *
 * General statements about a trial drug (how it works, what it is approved for, its known risks) are not
 * about this trial: they are recognised so that they are dropped, not shown (drugFacts stays empty).
 */
export type DescFacts = { objective: string[]; design: string[]; population: string[]; drugFacts: Array<{ drug: string; text: string }> };

type Dest = keyof Omit<DescFacts, 'drugFacts'> | 'drug' | 'drop';

// Section headings in detailed descriptions ("Background:", "Study design", "Run-in period:") and where they go.
const HEADING_DEST: Array<[RegExp, Dest]> = [
  [/^(background|introduction|rationale|significance|context|scientific background|state of the art|hypothes[ie]s|preliminary data|prior (?:work|studies))\b/i, 'drop'],
  [/^(objectives?|aims?|purpose|goals?|primary (?:objective|aim)|secondary (?:objectives?|aims?)|study (?:objectives?|aims?))\b/i, 'objective'],
  [/^(endpoints?|outcomes?|outcome measures?|primary (?:endpoint|outcome)|secondary (?:endpoints?|outcomes?))\b/i, 'drop'],  // in Outcomes already
  [/^(participants?|population|study population|subjects?|eligibility|inclusion|exclusion|patients?|recruitment)\b/i, 'population'],
  [/^(design|study design|methods?|methodology|procedures?|study procedures?|interventions?|treatment|treatment period|run-?in|run-?in period|follow-?up|randomi[sz]ation|blinding|dosing|dose|safety|monitoring|follicular response|stopping|statistic|sample size|analysis|study (?:conduct|plan|schedule|visits?)|visits?|protocol)\b/i, 'design'],
];

const OBJECTIVE = /\b(aims? (?:to|of|is)|objectives? (?:is|of|was)|purpose of (?:this|the)|goal of (?:this|the)|this (?:pilot |randomi[sz]ed |prospective |clinical |phase \w+ )*(?:study|trial|research|project) (?:will )?(?:aims?|evaluates?|investigates?|assess(?:es)?|compares?|examines?|tests?|is designed|seeks?))\b|^(?:to|we will|investigators? (?:will )?|(?:this study|we) (?:will )?)?\s*(?:determine|evaluate|assess|investigate|compare|examine|test|study|explore)s?\b(?! (?:visits?|period))|\b(?:was|is|will be) (?:done|performed|conducted) to (?:study|evaluate|assess|compare|determine)/i;
const DESIGN = /\b(randomi[sz]ed|randomly (?:assigned|allocated|divided)|double[- ]blind|single[- ]blind|open[- ]label|placebo[- ]controlled|single[- ]arm|pilot|crossover|cross-over|multi-?cent(?:er|re)|single[- ]cent(?:er|re)|run-?in|phase (?:i{1,3}v?|[1-4][ab]?)\b|prospective|will be (?:randomi[sz]ed|allocated|divided|assigned)|(?:divided|allocated|assigned) into|follow(?:ed)?[- ]up|every \d+ (?:days?|weeks?|months?)|visits?|monitor(?:ing|ed)|stopp?ed|discontinu|divided in ?to|groups? (?:[a-d1-4]\b|of)|consists? of|cohort|arms?\b)/i;
const POPULATION = /\b(?:will be (?:enrolled|recruited|included|invited)|(?:are|were) (?:enrolled|recruited|included)|aged \d|between the ages|age(?:d)? between)\b|\b(?:\d+|[a-z]+ty(?:[- ][a-z]+)?|hundred)\b[^.]{0,40}\b(?:women|men|patients|participants|couples|subjects)\b[^.]{0,40}\b(?:included|enrolled|recruited)\b/i;
const DOSE = /\b\d+(?:[.,]\d+)?\s?(?:mg|µg|mcg|ug|g|iu|ui|units?|ml)\b/i;
const DRUG_FACT = /\b(approved|licensed|authori[sz]ed|indicated for|antagonist|agonist|inhibitor|analog(?:ue)?|blocker|modulator|mechanism|acts (?:by|on|as)|binds|targets?|metaboli[sz]ed|half-life|principal (?:known )?risk|side effects?|adverse|contraindicat|investigational|off-label|by (?:targeting|reducing|inhibiting|blocking|activating|stimulating|suppressing|increasing|decreasing))\b/i;
// Sentences about other studies or the disease, not this trial.
const ELSEWHERE = /\b(published|reported|was shown|were shown|has been shown|have been shown|previous(?:ly)?|prior stud|earlier stud|in (?:mice|rats|animals|vitro)|animal (?:models?|studies)|preclinical|et al|a (?:recent |large )?(?:study|series|meta-analysis|trial) (?:of|in|by|published|found)|literature|is (?:a|the) (?:common|leading|major)|affects? (?:about|approximately|up to)|prevalence|incidence of|traditionally|has (?:long )?been (?:viewed|considered)|growing evidence|emerging evidence|it is (?:known|believed|thought)|(?:are|is) (?:widely|commonly|routinely|frequently) used|have been (?:subjected|used|tried|proposed|suggested)|remains? (?:unclear|controversial|debated))\b/i;

function sentences(text: string): string[] {
  return text.replace(/\\([<>≥≤])/g, '$1').replace(/\b(e\.g|i\.e|vs|approx|et al|Dr|no)\./gi, m => m.replace('.', '∯'))
    .split(/(?<=[.!?])\s+(?=[A-Z(“"])|\n+/).map(s => s.replace(/∯/g, '.').trim()).filter(s => s.length > 25);
}

function words(s: string): Set<string> {
  return new Set(s.toLowerCase().replace(/[^a-z0-9≥≤>< ]/g, ' ').split(/\s+/).filter(w => w.length > 3));
}

/** Most of the sentence's words already appear in text shown elsewhere on the page. */
function alreadyShown(s: string, shown: Set<string>): boolean {
  const w = [...words(s)];
  return w.length > 0 && w.filter(x => shown.has(x)).length / w.length >= 0.75;
}

function parts(text: string): Array<{ dest: Dest | null; body: string }> {
  // A heading is a short line ending in a colon ("Run-in period:") or a short line on its own.
  const out: Array<{ dest: Dest | null; body: string }> = [];
  let dest: Dest | null = null;
  let buf: string[] = [];
  const flush = () => { if (buf.join(' ').trim()) out.push({ dest, body: buf.join('\n') }); buf = []; };
  for (const line of text.split(/\n/)) {
    const t = line.trim().replace(/^[#*_\s]+|[*_\s]+$/g, '');
    const inline = t.match(/^([A-Z][A-Za-z /&-]{2,40}):\s+(\S.*)$/);
    const isHeading = (t.length <= 50 && /:$/.test(t)) || (t.length <= 40 && /^[A-Z][A-Za-z /&-]+$/.test(t) && !/[.]/.test(t) && HEADING_DEST.some(([rx]) => rx.test(t)));
    if (isHeading || (inline && HEADING_DEST.some(([rx]) => rx.test(inline[1])))) {
      flush();
      const h = (inline ? inline[1] : t).replace(/:$/, '').trim();
      dest = HEADING_DEST.find(([rx]) => rx.test(h))?.[1] ?? null;
      if (inline && !isHeading) buf.push(inline[2]);
    } else buf.push(line);
  }
  flush();
  return out;
}

export function describeTrial(summary: string, detail: string, drugNames: string[], shownText: string): DescFacts {
  const facts: DescFacts = { objective: [], design: [], population: [], drugFacts: [] };
  const shown = words(shownText);
  const names = drugNames.filter(n => n.length > 2).map(n => ({ name: n, rx: new RegExp(`\\b${n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i') }));
  const seen = new Set<string>();
  const add = (key: keyof Omit<DescFacts, 'drugFacts'>, s: string) => {
    const k = s.toLowerCase().slice(0, 80);
    if (!seen.has(k) && (key === 'objective' || !alreadyShown(s, shown))) { seen.add(k); facts[key].push(s); }
  };
  let lastDrug = '';  // "Its principal known risk is …" follows a sentence about the drug
  const drugFact = (s: string) => {
    const follow = lastDrug && /^(?:its|it|this drug|the drug)\b/i.test(s) && DRUG_FACT.test(s.replace(/\bit\b|\bits\b/gi, '')) || (lastDrug && /^its\b/i.test(s)) ? lastDrug : '';
    const hit = follow ? { name: follow } : names.find(n => n.rx.test(s));
    if (!hit || !DRUG_FACT.test(s) || ELSEWHERE.test(s) || /^(?:all |the )?(?:participants|patients|women|men|subjects|couples)\b/i.test(s) || /\b(?:in|of) \d+ (?:women|men|patients)\b/i.test(s)) return false;
    const k = s.toLowerCase().slice(0, 80);
    seen.add(k);  // recognised and dropped: background about the drug, not about this trial
    lastDrug = hit.name;
    return true;
  };
  for (const { dest, body } of [...parts(summary || ''), ...parts(detail || '')]) {
    for (const s of sentences(body)) {
      if (/\?\s*$/.test(s)) continue;  // a research question, not a fact
      const before = lastDrug;
      lastDrug = '';
      if (before && /^its?\b/i.test(s)) { lastDrug = before; if (drugFact(s)) continue; }
      if (dest === 'drop') { drugFact(s); continue; }  // background keeps only what it says about a trial drug
      if (dest && dest !== 'drug') {
        if (drugFact(s)) continue;
        if (ELSEWHERE.test(s) && dest !== 'objective') continue;
        add(dest === 'design' && POPULATION.test(s) && !DESIGN.test(s) ? 'population' : dest, s);
        continue;
      }
      // Text without a heading: sorted one sentence at a time; the rest is background.
      if (OBJECTIVE.test(s)) add('objective', s);
      else if (drugFact(s)) continue;
      else if (ELSEWHERE.test(s)) continue;
      else if (DESIGN.test(s) || (DOSE.test(s) && names.some(n => n.rx.test(s)))) add('design', s);
      else if (POPULATION.test(s)) add('population', s);
    }
  }
  facts.objective = facts.objective.slice(0, 4);
  facts.population = facts.population.slice(0, 4);
  facts.design = facts.design.slice(0, 12);
  facts.drugFacts = facts.drugFacts.slice(0, 6);
  return facts;
}
