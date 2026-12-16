// Supabase Edge Function "run-sync": lets editors start a manual sync from the website.
//
// The website is a static GitHub Pages site and cannot hold a GitHub key, so this small function does it:
//   1. checks that the caller is signed in and listed in public.editors,
//   2. records who asked for what (public.sync_requests),
//   3. asks GitHub Actions to run "Update trials and deploy GitHub Pages" for the chosen agents,
//   4. reports the latest runs, so the Agents page can show "queued / running / finished".
//
// Secrets (Supabase dashboard → Edge Functions → Secrets):
//   GH_SYNC_TOKEN  a fine-grained GitHub token for this repository only, permission "Actions: Read and write"
//   GH_REPO        optional, default obeybasedata/fertility-trials-platform
//   SITE_ORIGINS   optional, default https://obeybasedata.github.io,http://localhost:3000
// SUPABASE_URL and SUPABASE_ANON_KEY are provided by Supabase automatically.
import { createClient } from 'npm:@supabase/supabase-js@2';

const REPO = Deno.env.get('GH_REPO') ?? 'obeybasedata/fertility-trials-platform';
const WORKFLOW = 'update-and-deploy.yml';
const TOKEN = Deno.env.get('GH_SYNC_TOKEN') ?? '';
const ORIGINS = (Deno.env.get('SITE_ORIGINS') ?? 'https://obeybasedata.github.io,http://localhost:3000').split(',').map(s => s.trim());
const TARGETS = ['all', 'clinicaltrials.gov', 'ctis', 'eudract', 'isrctn', 'irct', 'anzctr', 'chictr', 'ctri', 'jrct', 'news', 'papers', 'drugs'];
const MAX_PER_HOUR = 6;

function cors(origin: string | null): Record<string, string> {
  return {
    'Access-Control-Allow-Origin': origin && ORIGINS.includes(origin) ? origin : ORIGINS[0],
    'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type',
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Vary': 'Origin',
  };
}

async function github(path: string, init: RequestInit = {}): Promise<Response> {
  return await fetch(`https://api.github.com/repos/${REPO}${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${TOKEN}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'fertility-trials-run-sync', ...(init.headers ?? {}) },
  });
}

Deno.serve(async (req: Request) => {
  const headers = { ...cors(req.headers.get('Origin')), 'Content-Type': 'application/json' };
  const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers });
  if (req.method === 'OPTIONS') return new Response('ok', { headers });
  if (req.method !== 'POST') return reply(405, { error: 'Use POST.' });
  if (!TOKEN) return reply(503, { error: 'Manual sync is not set up yet: the GitHub token (GH_SYNC_TOKEN) is missing in Supabase.' });

  // Who is asking? The user's own session decides, through the database's is_editor() rule.
  const sb = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('SUPABASE_ANON_KEY')!, {
    global: { headers: { Authorization: req.headers.get('Authorization') ?? '' } },
    auth: { persistSession: false },
  });
  const { data: { user } } = await sb.auth.getUser();
  if (!user) return reply(401, { error: 'Sign in to start a sync.' });
  const { data: isEditor } = await sb.rpc('is_editor');
  if (!isEditor) return reply(403, { error: 'Only editors can start a sync.' });

  let body: { action?: string; agents?: string[] } = {};
  try { body = await req.json(); } catch { /* empty body = status */ }

  // Latest runs of the workflow (newest first), with who asked for each manual one.
  const status = async () => {
    const r = await github(`/actions/workflows/${WORKFLOW}/runs?per_page=10`);
    if (!r.ok) return { runs: [], error: `GitHub answered ${r.status}${r.status === 401 || r.status === 403 ? ': check the GH_SYNC_TOKEN permissions' : ''}.` };
    const j = await r.json();
    const runs = (j.workflow_runs ?? []).map((w: Record<string, unknown>) => ({
      id: w.id, title: w.display_title, event: w.event, status: w.status, conclusion: w.conclusion,
      created_at: w.created_at, updated_at: w.updated_at, started_at: w.run_started_at, url: w.html_url,
    }));
    const { data: requests } = await sb.from('sync_requests').select('at, email, agents').order('at', { ascending: false }).limit(20);
    return { runs, requests: requests ?? [] };
  };

  if (body.action !== 'start') return reply(200, await status());

  const agents = [...new Set((body.agents ?? []).map(a => String(a).toLowerCase().trim()))].filter(Boolean);
  if (!agents.length || agents.some(a => !TARGETS.includes(a))) return reply(400, { error: `Choose from: ${TARGETS.join(', ')}.` });
  const list = agents.includes('all') ? 'all' : agents.sort().join(',');

  // Fair use: a few manual runs an hour, and never two identical ones waiting at once.
  const hourAgo = new Date(Date.now() - 3600_000).toISOString();
  const { count } = await sb.from('sync_requests').select('id', { count: 'exact', head: true }).gte('at', hourAgo);
  if ((count ?? 0) >= MAX_PER_HOUR) return reply(429, { error: `${MAX_PER_HOUR} manual syncs were started in the last hour. Please wait a little.` });
  const current = await status();
  const waiting = current.runs.find((r: { status: string; title: string }) => r.status !== 'completed' && r.title === `Manual sync: ${list}`);
  if (waiting) return reply(409, { error: 'This sync is already queued or running.', ...current });

  const { error: logError } = await sb.from('sync_requests').insert({ agents: list });
  if (logError) return reply(500, { error: `Could not record the request: ${logError.message}` });
  const r = await github(`/actions/workflows/${WORKFLOW}/dispatches`, {
    method: 'POST',
    body: JSON.stringify({ ref: 'main', inputs: { force: 'true', agents: list } }),
  });
  if (r.status !== 204) return reply(502, { error: `GitHub did not start the sync (${r.status}): ${(await r.text()).slice(0, 200)}` });
  await new Promise(res => setTimeout(res, 2500)); // let GitHub list the new run
  return reply(200, { started: list, ...(await status()) });
});
