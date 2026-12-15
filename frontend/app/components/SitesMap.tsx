'use client';

/**
 * Study-site maps (Leaflet + OpenStreetMap tiles, credited on the map).
 * Leaflet touches `window`, so it is loaded only in the browser.
 */
import 'leaflet/dist/leaflet.css';
import Link from 'next/link';
import { useEffect, useMemo, useRef, useState } from 'react';
import { loadJson } from '../lib/data';

export type Site = [name: string, city: string, country: string, lat: number, lon: number, status: string];
export type Nearby = [trialId: string, km: number, site: string, sameDrug: boolean];
export type SitesData = { radius_km: number; generated_at: string; trials: Record<string, { sites: Site[]; nearby: Nearby[] }> };

export function useSites() {
  const [data, setData] = useState<SitesData | null>(null);
  useEffect(() => { loadJson<SitesData>('sites').then(setData).catch(() => setData({ radius_km: 25, generated_at: '', trials: {} })); }, []);
  return data;
}

export type MapPoint = { lat: number; lon: number; label: string; sub?: string; href?: string; tone: 'main' | 'other' | 'muted' };
const TONE = { main: '#0f766e', other: '#d97706', muted: '#94a3b8' };
const esc = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

export function PointsMap({ points, height = 360, circlesKm = 0 }: { points: MapPoint[]; height?: number; circlesKm?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || !points.length) return;
    let map: import('leaflet').Map | null = null;
    let cancelled = false;
    import('leaflet').then(L => {
      if (cancelled || !ref.current) return;
      map = L.map(ref.current, { scrollWheelZoom: false, worldCopyJump: true }).setView([points[0].lat, points[0].lon], 5);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
      const layer = L.featureGroup().addTo(map);
      points.forEach(p => {
        if (circlesKm && p.tone === 'main') L.circle([p.lat, p.lon], { radius: circlesKm * 1000, color: TONE.main, weight: 1, fillOpacity: 0.05 }).addTo(layer);
        const m = L.circleMarker([p.lat, p.lon], { radius: p.tone === 'main' ? 7 : 5, color: '#fff', weight: 2, fillColor: TONE[p.tone], fillOpacity: 0.95 });
        const body = `<strong>${esc(p.label)}</strong>${p.sub ? `<br><span style="color:#64748b">${esc(p.sub)}</span>` : ''}${p.href ? `<br><a href="${p.href}">Open trial</a>` : ''}`;
        m.bindPopup(body).addTo(layer);
      });
      const b = layer.getBounds();
      if (b.isValid()) map.fitBounds(b.pad(0.2), { maxZoom: 11 });
    });
    return () => { cancelled = true; map?.remove(); };
  }, [points, circlesKm]);
  if (!points.length) return null;
  return <div ref={ref} className="sites-map" style={{ height }} role="region" aria-label="Map of study sites" />;
}

/** Trial page: this trial's sites, and other tracked trials with an active site within 25 km. */
export function TrialSitesBlock({ trialId, titleOf, hrefOf }: { trialId: string; titleOf: (id: string) => string; hrefOf: (id: string) => string }) {
  const data = useSites();
  const entry = data?.trials[trialId];
  const [showMap, setShowMap] = useState(true);
  const points: MapPoint[] = useMemo(() => {
    if (!entry || !data) return [];
    const nearbyIds = new Set(entry.nearby.map(n => n[0]));
    return [
      ...entry.sites.map(s => ({ lat: s[3], lon: s[4], label: s[0], sub: [s[1], s[2], s[5] && s[5].replaceAll('_', ' ').toLowerCase()].filter(Boolean).join(' · '), tone: 'main' as const })),
      ...Object.entries(data.trials).filter(([id]) => nearbyIds.has(id)).flatMap(([id, e]) => e.sites
        .filter(s => entry.sites.some(m => Math.abs(m[3] - s[3]) < 0.5 && Math.abs(m[4] - s[4]) < 0.5))
        .map(s => ({ lat: s[3], lon: s[4], label: titleOf(id).slice(0, 90), sub: `${id} · ${s[0]}`, href: hrefOf(id), tone: 'other' as const }))),
    ];
  // titleOf/hrefOf are stable lookups for this page
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entry, data]);
  if (!data) return <p className="t-meta">Loading sites…</p>;
  if (!entry) return <p className="t-meta">This record publishes no site coordinates, so it cannot be placed on the map.</p>;
  return <>
    <div className="map-legend"><span><i style={{ background: TONE.main }} />This trial’s sites ({entry.sites.length})</span>
      {entry.nearby.length > 0 && <span><i style={{ background: TONE.other }} />Other active trials within {data!.radius_km} km ({entry.nearby.length})</span>}
      <button className="linklike" onClick={() => setShowMap(v => !v)}>{showMap ? 'Hide map' : 'Show map'}</button></div>
    {showMap && <PointsMap points={points} circlesKm={data!.radius_km} />}
    {entry.nearby.length > 0 ? <div style={{ overflowX: 'auto', marginTop: 12 }}><table className="mini">
      <thead><tr><th>Competing trial nearby</th><th>Closest site</th><th className="num">Distance</th><th>Same drug</th></tr></thead>
      <tbody>{entry.nearby.map(([id, km, site, same]) => <tr key={id}>
        <td><Link href={hrefOf(id)}>{titleOf(id) || id}</Link><div className="t-meta mono">{id}</div></td>
        <td>{site}</td><td className="num nowrap">{km} km</td><td>{same ? 'Yes' : '—'}</td>
      </tr>)}</tbody></table></div>
      : <p className="t-meta">No other tracked trial is recruiting within {data!.radius_km} km of this trial’s sites.</p>}
  </>;
}
