'use client';

// SPDX-License-Identifier: Apache-2.0

// "Rivers to watch": the gauges that matter right now, beside the map. A fresh gauge is listed when it
// is at alert level or above, rising, or has heavy rain in its basin in the last 24 h (lib/basinRain.ts),
// the early sign before the river reacts. Worst status first, then the soonest to reach its next level,
// then the wettest basin. Clicking a row zooms the map to that gauge and opens its popup.

import { useEffect, useState } from 'react';
import { api, type IrrigationStation } from '@/lib/api';
import { basinRainByGauge, isHeavy, loadBasins, type BasinRain } from '@/lib/basinRain';
import { LEVEL_NAME, STATUS_COLOR, STATUS_LABEL, STATUS_TEXT, aboutHours } from '@/lib/gaugeStatus';
import { ui } from '@/lib/ui';

const SHOW = 8;
const RANK = { major: 3, minor: 2, alert: 1, normal: 0, unknown: 0 } as const;

export default function RiversToWatch({ gauges, onSelect }: { gauges: IrrigationStation[]; onSelect: (g: IrrigationStation) => void }) {
  const [rain, setRain] = useState<Map<string, BasinRain>>(new Map());
  useEffect(() => {
    Promise.all([loadBasins(), api.getRain24h()])
      .then(([basins, r]) => setRain(basinRainByGauge(basins, r.stations ?? [])))
      .catch(() => {}); // without basin rain the list falls back to level and trend
  }, []);

  const wet = (g: IrrigationStation) => (isHeavy(rain.get(g.station)) ? rain.get(g.station) : undefined);
  const watch = gauges
    .filter((g) => !g.stale && g.lat != null && g.lon != null && (RANK[g.status] > 0 || g.trend === 'rising' || wet(g)))
    .sort((a, b) => RANK[b.status] - RANK[a.status]
      || (a.eta_next_threshold?.hours ?? Infinity) - (b.eta_next_threshold?.hours ?? Infinity)
      || (wet(b)?.maxMm ?? 0) - (wet(a)?.maxMm ?? 0)
      || (b.rise_rate_m_per_h ?? 0) - (a.rise_rate_m_per_h ?? 0));
  if (!gauges.length) return null;

  return (
    <section aria-labelledby="rivers-to-watch" className={`${ui.card} ${ui.cardPad}`}>
      <div className="flex items-baseline gap-3">
        <h2 id="rivers-to-watch" className={ui.h2}>Rivers to watch</h2>
        <a href="#rivers" className={`ml-auto ${ui.link} text-sm`}>All gauges →</a>
      </div>
      {watch.length === 0 ? (
        <p className={`${ui.body} mt-3`}>No gauge is at alert level, rising, or has heavy rain in its basin right now.</p>
      ) : (
        <ul className="mt-2 divide-y divide-slate-700">
          {watch.slice(0, SHOW).map((g) => {
            const eta = g.eta_next_threshold;
            const rate = g.rise_rate_m_per_h;
            const b = wet(g);
            return (
              <li key={`${g.station}-${g.river}`}>
                <button type="button" onClick={() => onSelect(g)}
                  className="focus-ring flex w-full items-center gap-3 rounded py-2 text-left hover:bg-slate-700/40">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-white">{g.station}</span>
                    <span className="block truncate text-xs text-slate-400">
                      {g.river ?? 'River gauge'}
                      {g.water_level_m != null && <> · {g.water_level_m.toFixed(2)} m</>}
                      {g.trend === 'rising' && <> · rising{rate ? ` ${Math.round(rate * 100)} cm/h` : ''}</>}
                    </span>
                    {eta && <span className="block text-xs text-amber-300">{LEVEL_NAME[eta.level]} in {aboutHours(eta.hours)} at this rate</span>}
                    {b && (
                      <span className="block text-xs text-sky-300">
                        Heavy rain in its basin: {Math.round(b.maxMm)} mm at {b.maxAt} in 24 h
                        {b.gauges > 1 && <> (average {Math.round(b.meanMm)} mm, {b.gauges} gauges)</>}
                        {g.trend !== 'rising' && RANK[g.status] === 0 && <>; river not rising yet</>}
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 rounded px-2 py-0.5 text-xs font-bold" style={{ background: STATUS_COLOR[g.status], color: STATUS_TEXT[g.status] }}>
                    {STATUS_LABEL[g.status]}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {watch.length > SHOW && <p className={`${ui.muted} mt-2`}>{watch.length - SHOW} more in the river status table.</p>}
    </section>
  );
}
