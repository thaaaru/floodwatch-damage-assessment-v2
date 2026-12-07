// SPDX-License-Identifier: Apache-2.0

// Rain that has already fallen in each river gauge's basin: the live NBRO gauges inside the basin outline,
// last 24 h. Heavy basin rain on a gauge that is not rising yet is the early sign "Rivers to watch" flags.
// ponytail: the whole basin, not only the part upstream of the gauge; good enough where a basin has one gauge.

import type { Rain24hStation } from './api';
import { RAIN_PULSE_MM } from './mapPalette';

export const HEAVY_MAX_MM = RAIN_PULSE_MM; // one gauge at the level the map pulses (100 mm)
export const HEAVY_MEAN_MM = 50; // or the basin average, across at least 2 gauges

let basinsPromise: Promise<GeoJSON.FeatureCollection> | null = null;
export function loadBasins(): Promise<GeoJSON.FeatureCollection> {
  basinsPromise ??= fetch('/data/river_basins.geojson').then((r) => {
    if (!r.ok) throw new Error(`basins ${r.status}`);
    return r.json();
  });
  return basinsPromise;
}

export interface BasinRain { basin: string; gauges: number; meanMm: number; maxMm: number; maxAt: string }

type Ring = number[][];
function inRing(lon: number, lat: number, ring: Ring): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
function inGeometry(lon: number, lat: number, g: GeoJSON.Geometry): boolean {
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : [];
  return polys.some(([outer, ...holes]) => inRing(lon, lat, outer) && !holes.some((h) => inRing(lon, lat, h)));
}

/** River gauge name -> 24 h rain in its basin, from fresh NBRO gauges only. */
export function basinRainByGauge(basins: GeoJSON.FeatureCollection, rain: Rain24hStation[]): Map<string, BasinRain> {
  const live = rain.filter((r) => !r.stale);
  const out = new Map<string, BasinRain>();
  for (const f of basins.features) {
    const gaugeNames: string[] = f.properties?.gauges ?? [];
    if (!gaugeNames.length || !f.geometry) continue;
    const inside = live.filter((r) => inGeometry(r.lon, r.lat, f.geometry));
    if (!inside.length) continue;
    const wettest = inside.reduce((a, b) => (b.rain_24h_mm > a.rain_24h_mm ? b : a));
    const stat: BasinRain = {
      basin: f.properties?.name ?? '',
      gauges: inside.length,
      meanMm: inside.reduce((s, r) => s + r.rain_24h_mm, 0) / inside.length,
      maxMm: wettest.rain_24h_mm,
      maxAt: wettest.name,
    };
    gaugeNames.forEach((g) => out.set(g, stat));
  }
  return out;
}

export const isHeavy = (b?: BasinRain) =>
  !!b && (b.maxMm >= HEAVY_MAX_MM || (b.gauges >= 2 && b.meanMm >= HEAVY_MEAN_MM));
