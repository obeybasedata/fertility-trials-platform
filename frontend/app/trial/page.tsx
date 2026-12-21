'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo } from 'react';
import { TrialDetail } from '../components/TrialDetail';
import { BackIcon, TopBar } from '../components/ui';
import { useDataset, useFullTrial } from '../lib/data';

export default function TrialPage() {
  return <Suspense fallback={null}><TrialInner /></Suspense>;
}

function TrialInner() {
  const { trials, drugs, metadata, loading, error } = useDataset();
  const router = useRouter();
  const id = useSearchParams().get('id') || '';
  const trial = useMemo(() => trials.find(t => t.registry_id === id) || null, [trials, id]);
  const { full, loading: rawLoading } = useFullTrial(trial);
  const drugsById = useMemo(() => new Map(drugs.map(d => [d.id, d])), [drugs]);
  const titles = useMemo(() => new Map(trials.map(t => [t.registry_id, t.title])), [trials]);

  useEffect(() => { if (trial) document.title = `${trial.registry_id} · ${trial.title}`; }, [trial]);

  function goBack(e: React.MouseEvent) {
    // Return to the list the user came from (keeps filters); fall back to the trials page.
    if (window.history.length > 1 && document.referrer.startsWith(window.location.origin)) { e.preventDefault(); router.back(); }
  }

  return <>
    <TopBar active="trials" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="crumbs"><Link href="/" onClick={goBack}><BackIcon /> Back to trials</Link></div>
      {loading && <div className="card empty">Loading trial…</div>}
      {error && <div className="card note">{error}</div>}
      {!loading && !error && !trial && <div className="card empty"><strong>Trial not found</strong>{id ? `${id} is not in the tracked dataset.` : 'No trial selected.'} <Link href="/">Browse all trials</Link></div>}
      {trial && rawLoading && <div className="card empty">Loading trial…</div>}
      {full && !rawLoading && <TrialDetail key={full.registry_id} trial={full} drugsById={drugsById} titles={titles} />}
      <footer className="footer">Data from public clinical trial registries: ClinicalTrials.gov, CTIS, ISRCTN, ANZCTR, IRCT and the EU Clinical Trials Register.</footer>
    </main>
  </>;
}
