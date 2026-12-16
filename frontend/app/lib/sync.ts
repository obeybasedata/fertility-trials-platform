'use client';

import { useCallback, useEffect, useState } from 'react';
import { invokeFunction, useEditing } from './editing';

/** What a manual sync can run (same keys as backend/app/sync_job.py SYNC_TARGETS). */
export const SYNC_EXTRA: Array<{ key: string; label: string; detail: string }> = [
  { key: 'news', label: 'News', detail: 'Company press and investor pages' },
  { key: 'papers', label: 'PubMed papers', detail: 'Papers per drug and per trial' },
  { key: 'drugs', label: 'Drug information', detail: 'FDA labels, EMA approvals, Orange Book patents' },
];

export type SyncRun = { id: number; title: string; event: string; status: string; conclusion: string | null; created_at: string; updated_at: string; started_at: string; url: string };
export type SyncRequest = { at: string; email: string; agents: string };
type StatusAnswer = { runs: SyncRun[]; requests?: SyncRequest[]; started?: string; error?: string };

/** Agents in a run's title ("Manual sync: ctis,news" → ['ctis','news']; nightly or pushed runs → ['all']). */
export function runAgents(run: SyncRun): string[] {
  const m = run.title?.match(/^Manual sync: (.+)$/);
  return m ? m[1].split(',').map(s => s.trim()) : ['all'];
}

export function useManualSync() {
  const ed = useEditing();
  const canSync = ed.configured && Boolean(ed.email) && ed.isEditor;
  const [runs, setRuns] = useState<SyncRun[]>([]);
  const [requests, setRequests] = useState<SyncRequest[]>([]);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [starting, setStarting] = useState<string | null>(null);
  const [notSetUp, setNotSetUp] = useState(false);

  const apply = (d: StatusAnswer | null) => {
    if (!d) return;
    if (Array.isArray(d.runs)) setRuns(d.runs);
    if (Array.isArray(d.requests)) setRequests(d.requests);
  };
  const refresh = useCallback(async () => {
    if (!canSync) return;
    const { data, error: e, status } = await invokeFunction<StatusAnswer>('run-sync', { action: 'status' });
    apply(data);
    setNotSetUp(status === 404 || status === 503);
    setError(e || data?.error || '');
  }, [canSync]);

  const active = runs.filter(r => r.status !== 'completed');
  // Check every 20 s while a run is waiting or running, otherwise every 2 minutes.
  useEffect(() => {
    if (!canSync) return;
    refresh();
    const id = setInterval(refresh, active.length ? 20_000 : 120_000);
    return () => clearInterval(id);
  }, [canSync, refresh, active.length]);

  const start = async (agents: string[], label: string) => {
    setStarting(agents.join(',')); setError(''); setMessage('');
    const { data, error: e } = await invokeFunction<StatusAnswer>('run-sync', { action: 'start', agents });
    apply(data);
    setStarting(null);
    if (e) setError(e);
    else setMessage(`${label}: sync started. It usually takes 5–25 minutes, then the site updates itself.`);
  };
  /** The waiting or running run that covers this agent, if any. */
  const runFor = (key: string) => active.find(r => { const a = runAgents(r); return a.includes('all') || a.includes(key); });
  const who = (run: SyncRun) => {
    if (!run.title?.startsWith('Manual sync: ')) return run.event === 'schedule' ? 'Nightly schedule' : run.event === 'push' ? 'Code update' : run.event;
    const t = new Date(run.created_at).getTime();
    const req = requests.find(q => `Manual sync: ${q.agents}` === run.title && Math.abs(new Date(q.at).getTime() - t) < 5 * 60_000);
    return req ? req.email : 'GitHub (by hand)';
  };
  return { canSync, signedIn: Boolean(ed.email), configured: ed.configured, runs, active, error, message, starting, notSetUp, start, runFor, who, refresh };
}
