'use client';

/**
 * On-site editing (drug profiles), backed by Supabase.
 * The site stays read-only when NEXT_PUBLIC_SUPABASE_URL / NEXT_PUBLIC_SUPABASE_ANON_KEY are not set.
 * Value shown for a field = latest edit, else researched value, else automatic value.
 */
import type { SupabaseClient } from '@supabase/supabase-js';
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';

const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';
const CONFIGURED = Boolean(URL_ && KEY);
let client: Promise<SupabaseClient> | null = null;
/** The Supabase library loads only when editing is configured, so read-only visitors don't download it. */
function sb(): Promise<SupabaseClient> | null {
  if (!CONFIGURED) return null;
  if (!client) client = import('@supabase/supabase-js').then(m => m.createClient(URL_, KEY, { auth: { persistSession: true, autoRefreshToken: true } }));
  return client;
}

export type Edit = { id: number; drug_id: string; field: string; value: unknown; note: string | null; editor: string; created_at: string };
export type ItemKind = 'milestone' | 'result' | 'trial' | 'news' | 'upcoming';
export type Item = { id: number; drug_id: string; kind: ItemKind; data: Record<string, unknown>; hidden: boolean; editor: string; created_at: string };

export type FollowKind = 'trial' | 'drug' | 'company' | 'search';
export type Follow = { id: number; kind: FollowKind; target: string; label: string; created_at: string };
type Ctx = {
  configured: boolean; ready: boolean; email: string | null; error: string;
  /** Signed in and listed in the editors table: may change drug profiles. */
  isEditor: boolean;
  follows: Follow[];
  following: (kind: FollowKind, target: string) => Follow | undefined;
  follow: (kind: FollowKind, target: string, label: string) => Promise<string | null>;
  unfollow: (id: number) => Promise<string | null>;
  editsFor: (drugId: string) => Edit[];
  latest: (drugId: string, field: string) => Edit | undefined;
  itemsFor: (drugId: string, kind: ItemKind) => Item[];
  hiddenItemsFor: (drugId: string) => Item[];
  signIn: (email: string, password: string) => Promise<string | null>;
  signOut: () => Promise<void>;
  saveEdit: (drugId: string, field: string, value: unknown, note?: string) => Promise<string | null>;
  saveItem: (drugId: string, kind: ItemKind, data: Record<string, unknown>) => Promise<string | null>;
  setItemHidden: (id: number, hidden: boolean) => Promise<string | null>;
};
const EditingContext = createContext<Ctx | null>(null);

export function EditingProvider({ children }: { children: ReactNode }) {
  const [email, setEmail] = useState<string | null>(null);
  const [edits, setEdits] = useState<Edit[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [isEditor, setIsEditor] = useState(false);
  const [follows, setFollows] = useState<Follow[]>([]);
  const configured = CONFIGURED;

  const load = useCallback(async () => {
    const p = sb();
    if (!p) { setReady(true); return; }
    const c = await p;
    const [e, i] = await Promise.all([
      c.from('drug_edits').select('*').order('created_at', { ascending: false }).limit(5000),
      c.from('drug_items').select('*').order('created_at', { ascending: true }).limit(2000),
    ]);
    if (e.error || i.error) setError((e.error || i.error)!.message);
    setEdits((e.data as Edit[]) || []);
    setItems((i.data as Item[]) || []);
    setReady(true);
  }, []);

  const loadMine = useCallback(async (mail: string | null) => {
    const p = sb();
    if (!p || !mail) { setIsEditor(false); setFollows([]); return; }
    const c = await p;
    const [ed, fo] = await Promise.all([
      c.from('editors').select('email').limit(1),
      c.from('follows').select('id,kind,target,label,created_at').order('created_at', { ascending: false }),
    ]);
    // Older databases have no editors table yet: everyone signed in may edit, as before.
    setIsEditor(ed.error ? true : (ed.data || []).length > 0);
    setFollows(fo.error ? [] : (fo.data as Follow[]) || []);
  }, []);
  useEffect(() => { loadMine(email); }, [email, loadMine]);

  useEffect(() => {
    load();
    const p = sb();
    if (!p) return;
    let unsub = () => {};
    p.then(c => {
      c.auth.getSession().then(({ data }) => setEmail(data.session?.user.email ?? null));
      const { data } = c.auth.onAuthStateChange((_event, session) => setEmail(session?.user.email ?? null));
      unsub = () => data.subscription.unsubscribe();
    });
    return () => unsub();
  }, [load]);

  const value = useMemo<Ctx>(() => {
    const byDrug = new Map<string, Edit[]>();
    edits.forEach(e => { if (!byDrug.has(e.drug_id)) byDrug.set(e.drug_id, []); byDrug.get(e.drug_id)!.push(e); });
    return {
      configured, ready, email, error, isEditor, follows,
      following: (kind, target) => follows.find(f => f.kind === kind && f.target === target),
      async follow(kind, target, label) {
        const p = sb(); if (!p) return 'Following is not set up.'; const c = await p;
        const { error: err } = await c.from('follows').insert({ kind, target, label });
        if (!err) await loadMine(email);
        return err ? err.message : null;
      },
      async unfollow(id) {
        const p = sb(); if (!p) return 'Following is not set up.'; const c = await p;
        const { error: err } = await c.from('follows').delete().eq('id', id);
        if (!err) await loadMine(email);
        return err ? err.message : null;
      },
      editsFor: id => byDrug.get(id) || [],
      latest: (id, field) => (byDrug.get(id) || []).find(e => e.field === field),
      itemsFor: (id, kind) => items.filter(i => i.drug_id === id && i.kind === kind && !i.hidden),
      hiddenItemsFor: id => items.filter(i => i.drug_id === id && i.hidden),
      async signIn(mail, password) {
        const p = sb(); if (!p) return 'Editing is not set up.'; const c = await p;
        const { error: err } = await c.auth.signInWithPassword({ email: mail, password });
        return err ? err.message : null;
      },
      async signOut() { const p = sb(); if (p) await (await p).auth.signOut(); },
      async saveEdit(drugId, field, v, note) {
        const p = sb(); if (!p) return 'Editing is not set up.'; const c = await p;
        const { error: err } = await c.from('drug_edits').insert({ drug_id: drugId, field, value: v, note: note || null });
        if (!err) await load();
        return err ? err.message : null;
      },
      async saveItem(drugId, kind, data) {
        const p = sb(); if (!p) return 'Editing is not set up.'; const c = await p;
        const { error: err } = await c.from('drug_items').insert({ drug_id: drugId, kind, data });
        if (!err) await load();
        return err ? err.message : null;
      },
      async setItemHidden(id, hidden) {
        const p = sb(); if (!p) return 'Editing is not set up.'; const c = await p;
        const { error: err } = await c.from('drug_items').update({ hidden, updated_at: new Date().toISOString() }).eq('id', id);
        if (!err) await load();
        return err ? err.message : null;
      },
    };
  }, [configured, ready, email, error, isEditor, follows, edits, items, load, loadMine]);

  return <EditingContext.Provider value={value}>{children}</EditingContext.Provider>;
}

export function useEditing(): Ctx {
  const ctx = useContext(EditingContext);
  if (!ctx) throw new Error('useEditing must be used inside <EditingProvider>');
  return ctx;
}

/** Text form of a field value (lists joined), used in edit boxes and history. */
export function valueText(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.map(x => String(x)).join(', ');
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** A value saved to remove a field on purpose (different from "reset", which falls back to research). */
export const REMOVED = { removed: true } as const;
export function isRemoved(v: unknown): boolean {
  return Boolean(v && typeof v === 'object' && !Array.isArray(v) && (v as { removed?: unknown }).removed === true);
}

/** Cross-validation marks: field `check:<key>`, value {status, note}. */
export type CheckStatus = 'verified' | 'needs_fix';
export type Check = { status: CheckStatus; note?: string; editor: string; at: string };
export function checkOf(edits: Edit[], key: string): Check | null {
  const e = edits.find(x => x.field === `check:${key}`);
  const v = e?.value as { status?: CheckStatus; note?: string } | null | undefined;
  if (!e || !v || !v.status) return null;
  return { status: v.status, note: v.note || e.note || '', editor: e.editor, at: e.created_at };
}

/** One row of the manual edit log (Supabase table edit_log, written by database triggers). */
export type LogEntry = {
  id: number; at: string; editor: string; source: 'website' | 'database' | string; action: string;
  drug_id: string; field: string; item_kind: string | null; item_id: number | null;
  before: unknown; after: unknown; note: string | null;
};

/** Manual edits by everyone, newest first. Only editors can read the log; others get an empty list. */
export function useEditLog(enabled: boolean) {
  const [log, setLog] = useState<LogEntry[] | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    const p = sb();
    if (!p) { setLog([]); return; }
    const c = await p;
    const { data, error: err } = await c.from('edit_log').select('*').order('at', { ascending: false }).order('id', { ascending: false }).limit(5000);
    if (err) setError(/edit_log|relation|schema cache/i.test(err.message)
      ? 'The edit log is not set up yet: run supabase/schema.sql again in the Supabase SQL Editor (section 7 adds it).' : err.message);
    setLog((data as LogEntry[]) || []);
  }, []);
  useEffect(() => { if (enabled) load(); }, [enabled, load]);
  return { log, error, reload: load };
}

/** Call a Supabase Edge Function as the signed-in user. Returns the JSON answer, or the function's own error text. */
export async function invokeFunction<T>(name: string, body: Record<string, unknown>): Promise<{ data: T | null; error: string; status: number }> {
  const p = sb();
  if (!p) return { data: null, error: 'Sign-in is not set up on this site.', status: 0 };
  const client = await p;
  const { data, error } = await client.functions.invoke(name, { body });
  if (!error) return { data: data as T, error: '', status: 200 };
  const res = (error as { context?: Response }).context;
  let status = 0, text = error.message || 'The request failed.', extra: T | null = null;
  if (res && typeof res.json === 'function') {
    status = res.status;
    try { const j = await res.json(); text = j.error || text; extra = j as T; } catch { /* not JSON */ }
  }
  // Not deployed: Supabase answers 404 without the CORS headers, so the browser only sees "Failed to send a request".
  if (status === 404 || (!status && /Failed to send a request/i.test(text))) {
    status = 404;
    text = 'the run-sync function is not deployed in Supabase yet';
  }
  return { data: extra, error: text, status };
}
