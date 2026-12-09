'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo } from 'react';
import { TrialHistory, trialHref } from '../../components/TrialDetail';
import { BackIcon, TopBar } from '../../components/ui';
import { useDataset } from '../../lib/data';

export default function TrialHistoryPage() {
  return <Suspense fallback={null}><Inner /></Suspense>;
}

function Inner() {
  const { trials, metadata, loading, error } = useDataset();
  const id = useSearchParams().get('id') || '';
  const trial = useMemo(() => trials.find(t => t.registry_id === id) || null, [trials, id]);
  useEffect(() => { if (trial) document.title = `Change history · ${trial.registry_id}`; }, [trial]);
  return <>
    <TopBar active="changes" lastSync={metadata?.last_sync?.completed_at} loading={loading} error={error} />
    <main className="wrap">
      <div className="crumbs">
        <Link href="/changes/"><BackIcon /> Change history</Link>
        {id && <><span className="crumb-sep">/</span><Link href={trialHref(id)}>{id}</Link></>}
      </div>
      {loading && <div className="card empty">Loading…</div>}
      {error && <div className="card note">{error}</div>}
      {!loading && !error && !trial && <div className="card empty"><strong>Trial not found</strong>{id ? `${id} is not in the tracked dataset.` : 'No trial selected.'} <Link href="/">Browse all trials</Link></div>}
      {trial && <TrialHistory trial={trial} />}
      <footer className="footer">Changes are detected by the nightly sync, which compares each registry record with the version saved the night before.</footer>
    </main>
  </>;
}
