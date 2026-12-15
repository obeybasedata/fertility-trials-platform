'use client';

import { TopBar } from '../components/ui';
import { useDataset } from '../lib/data';

const BASE = 'https://obeybasedata.github.io/fertility-trials-platform/data';
const FILES: Array<[string, string]> = [
  ['trials.json', 'Every tracked trial record (all registries), with drug and company links, cross-registry groups and the full registry record.'],
  ['drugs.json', 'Drug profiles: class, mechanism, FDA label facts, US/EU approvals, Orange Book patents, researched fields.'],
  ['companies.json', 'One entry per sponsor company: trials led and joined, drugs, phases, countries.'],
  ['history.json', 'Every detected change to a trial (field, old value, new value, date).'],
  ['news.json', 'Company press releases linked to trials and drugs (with impact score), plus upcoming registry readouts.'],
  ['sites.json', 'Study sites with coordinates and competing trials within 25 km.'],
  ['trial_papers.json', 'PubMed papers that report each trial’s registry number.'],
  ['publications.json', 'PubMed paper counts per drug (papers per drug in publications/<drug>.json).'],
  ['abstracts.json', 'Conference abstracts (ESHRE, ASRM …) linked to drugs and trials.'],
  ['health.json', 'Data-quality checks, agent status and the run log.'],
  ['metadata.json', 'Last sync time and record counts.'],
];

export default function ApiPage() {
  const { metadata, loading, error } = useDataset();
  return <>
    <TopBar active="health" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="page-head">
        <h2>API &amp; MCP access</h2>
        <p>Everything on this site is published as JSON files, refreshed every night at 12:00 AM India time. Client tools can read them directly, or AI assistants can use the MCP server.</p>
      </div>
      <section className="card pad">
        <h3 style={{ marginTop: 0 }}>Data files (read-only, no key)</h3>
        <table className="mini"><thead><tr><th>File</th><th>What it holds</th></tr></thead>
          <tbody>{FILES.map(([f, d]) => <tr key={f}><td className="nowrap"><a className="mono" href={`${BASE}/${f}`} target="_blank" rel="noreferrer">{f}</a></td><td>{d}</td></tr>)}</tbody></table>
        <div className="hero-label" style={{ marginTop: 16 }}>Example (Python)</div>
        <pre className="code">{`import requests
trials = requests.get("${BASE}/trials.json").json()
recruiting = [t for t in trials if t["status"] == "RECRUITING" and "letrozole" in t.get("drug_ids", [])]
print(len(recruiting), recruiting[0]["registry_id"], recruiting[0]["title"])`}</pre>
      </section>
      <section className="card pad" style={{ marginTop: 16 }}>
        <h3 style={{ marginTop: 0 }}>MCP server for AI assistants</h3>
        <p>The repository folder <span className="mono">mcp_server</span> holds a small Model Context Protocol server. Claude Desktop, Claude Code and other MCP clients can then answer questions straight from this data, e.g. “Which Phase 3 letrozole trials are recruiting in Egypt?”.</p>
        <pre className="code">{`pip install "mcp>=1.2" httpx
python mcp_server/fertility_trials_mcp.py

# Claude Desktop: claude_desktop_config.json
{"mcpServers": {"fertility-trials": {"command": "python",
  "args": ["C:/path/to/mcp_server/fertility_trials_mcp.py"]}}}`}</pre>
        <p className="t-meta">Tools: search_trials, get_trial, get_drug, list_drugs, upcoming_readouts, recent_changes. Read-only; it changes nothing.</p>
      </section>
      <footer className="footer">Registry data belongs to the registries that publish it; please credit ClinicalTrials.gov, CTIS/EudraCT (EMA), ISRCTN, ANZCTR and IRCT when you reuse it.</footer>
    </main>
  </>;
}
