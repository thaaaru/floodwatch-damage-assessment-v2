// SPDX-License-Identifier: Apache-2.0

// Every colour the home map draws with, per theme. Layer code reads these; it holds no hex.
// One hue family per meaning: warm = gauge/flood status, blue = rain vs normal (more rain = darker; brighter on the dark map), teal/slate = facilities. No imports: scripts/check-palette.mjs
// loads this file on its own and fails the build if a contrast check below fails.

export type Theme = 'light' | 'dark';
export type StatusKey = 'normal' | 'none' | 'alert' | 'minor' | 'major';
export type FloodKey = 'alert' | 'minor' | 'major';

export interface Badge { fill: string; border: string; text: string }
export interface Swatch { fill: string; border: string }
export interface Palette {
  land: string; water: string; coast: string;
  landcover?: string; // park/wood/scrub/farm fill; unset keeps the base flavour's
  river: string; riverOpacity: number; riverWeight: number; mainRiverWeight: number;
  label: string; labelHalo: string; waterLabel: string;
  rain: [Badge, Badge, Badge, Badge, Badge]; // <50, 50–90, 90–110, 110–150, >150 %
  facility: Record<'hospital' | 'shelter', { fill: string; glyph: string }>;
  status: Record<StatusKey, { fill: string; stroke: string }>;
  basin: Record<FloodKey, { fillOpacity: number; stroke: string; weight: number }>;
  basinIdle: string; // 1px outline on basins that are not flooding
  ui: { panel: string; border: string; text: string; muted: string; accent: string; shadow: string; warn: string }; // warn: old-data text on the panel
  staleRing: string; // dashed ring round a gauge with no reading for 6 h+
  trendBadge: { bg: string; border: string; glyph: string };
  pill: { bg: string; text: string; border: string };
  // Official bulletins (lib/bulletins.ts). Landslide levels 1-3 use an earth (sand/ochre/rust) family and a
  // hatched square, so they never read as the flood yellow/orange/red; DMC impact circles are violet.
  landslide: [Badge, Badge, Badge];
  impact: { fill: string; stroke: string; fillOpacity: number };
}

// Values follow the approved prototype. Where it failed its own checks the colour was darkened
// just enough to pass; each is marked "was …".
export const PALETTES: Record<Theme, Palette> = {
  light: {
    // Protomaps "light" flavour land with its green landcover, cyan sea and blue rivers (user's reference).
    land: '#E2DFDA', water: '#9DDAEA', coast: '#7FB8C9',
    river: '#2563EB', riverOpacity: 0.7, riverWeight: 1, mainRiverWeight: 1.5,
    label: '#222222', labelHalo: 'rgba(255, 255, 255, 0.92)', waterLabel: '#4F6F8E',
    rain: [ // muted grey-blue for little rain, brightening to a vivid blue for the most
      { fill: '#E2E8F0', border: '#64748B', text: '#0F172A' },
      { fill: '#BFDBFE', border: '#2563EB', text: '#0F172A' },
      { fill: '#60A5FA', border: '#1D4ED8', text: '#0F172A' },
      { fill: '#2F80FF', border: '#1D4ED8', text: '#0F172A' },
      { fill: '#0A5CFF', border: '#FFFFFF', text: '#FFFFFF' },
    ],
    facility: {
      hospital: { fill: '#0F766E', glyph: '#FFFFFF' },
      shelter: { fill: '#334155', glyph: '#FFFFFF' },
    },
    status: {
      normal: { fill: '#16A34A', stroke: '#FFFFFF' },
      none: { fill: '#94A3B8', stroke: '#FFFFFF' },
      alert: { fill: '#EAB308', stroke: '#854D0E' },
      minor: { fill: '#F97316', stroke: '#9A3412' },
      major: { fill: '#DC2626', stroke: '#7F1D1D' },
    },
    basin: {
      alert: { fillOpacity: 0.15, stroke: '#EAB308', weight: 2 },
      minor: { fillOpacity: 0.15, stroke: '#F97316', weight: 2 },
      major: { fillOpacity: 0.2, stroke: '#DC2626', weight: 3 },
    },
    basinIdle: '#9AA3AD',
    ui: { panel: '#FFFFFF', border: '#DADDE1', text: '#1F2328', muted: '#5B636D', accent: '#1D5C8F', shadow: '0 2px 10px rgba(0, 0, 0, 0.14)', warn: '#B45309' },
    staleRing: '#475569',
    trendBadge: { bg: '#FFFFFF', border: '#222222', glyph: '#1A1A1A' },
    pill: { bg: '#1A1A1A', text: '#FFFFFF', border: '#FFFFFF' },
    landslide: [
      { fill: '#E8D5A3', border: '#6B4F1D', text: '#3B2A0E' },
      { fill: '#B7791F', border: '#3B2A0E', text: '#1C1917' },
      { fill: '#8B2E16', border: '#FFFFFF', text: '#FFFFFF' },
    ],
    impact: { fill: '#7C3AED', stroke: '#4C1D95', fillOpacity: 0.28 },
  },
  dark: {
    land: '#2B3038', water: '#1D2A38', coast: '#4A5562',
    river: '#5C86AD', riverOpacity: 0.6, riverWeight: 1.1, mainRiverWeight: 1.7,
    label: '#ECECEC', labelHalo: 'rgba(0, 0, 0, 0.9)', waterLabel: '#7FA3C4',
    rain: [ // same ramp reversed: more rain = brighter against the dark land
      { fill: '#1E3A8A', border: '#93C5FD', text: '#FFFFFF' },
      { fill: '#1D4ED8', border: '#93C5FD', text: '#FFFFFF' },
      { fill: '#3B82F6', border: '#0F172A', text: '#0F172A' },
      { fill: '#93C5FD', border: '#0F172A', text: '#0F172A' },
      { fill: '#DBEAFE', border: '#0F172A', text: '#0F172A' },
    ],
    facility: {
      hospital: { fill: '#5EEAD4', glyph: '#042F2E' },
      shelter: { fill: '#E2E8F0', glyph: '#1E293B' },
    },
    status: {
      normal: { fill: '#2BB673', stroke: '#0E1116' },
      none: { fill: '#8A929C', stroke: '#0E1116' },
      alert: { fill: '#FFD23F', stroke: '#3A2E00' },
      minor: { fill: '#FF8C1A', stroke: '#3D1E00' },
      major: { fill: '#FF3B30', stroke: '#3D0000' },
    },
    basin: {
      alert: { fillOpacity: 0.15, stroke: '#FFE07A', weight: 1.5 },
      minor: { fillOpacity: 0.22, stroke: '#FFB066', weight: 2 },
      major: { fillOpacity: 0.28, stroke: '#FF7A70', weight: 3 },
    },
    basinIdle: '#6B7480',
    ui: { panel: '#232831', border: '#3A414B', text: '#ECEDEF', muted: '#A3AAB3', accent: '#8FC1EA', shadow: '0 2px 10px rgba(0, 0, 0, 0.45)', warn: '#FBBF24' },
    staleRing: '#CBD5E1',
    trendBadge: { bg: '#FFFFFF', border: '#222222', glyph: '#1A1A1A' },
    pill: { bg: '#1A1A1A', text: '#FFFFFF', border: '#FFFFFF' },
    landslide: [
      { fill: '#E8D5A3', border: '#1C1917', text: '#3B2A0E' },
      { fill: '#C98A2B', border: '#1C1917', text: '#1C1917' },
      { fill: '#A33A1C', border: '#FFFFFF', text: '#FFFFFF' },
    ],
    impact: { fill: '#A78BFA', stroke: '#DDD6FE', fillOpacity: 0.3 },
  },
};

export const MARKER_RING = '#FFFFFF';

export const RAIN_BANDS = [
  { max: 50, label: '<50%' },
  { max: 90, label: '50–90%' },
  { max: 110, label: '90–110%' },
  { max: 150, label: '110–150%' },
  { max: Infinity, label: '>150%' },
] as const;
// One blue scale for every rain gauge drop (Met Dept and NBRO): pale when dry, most vivid at the highest totals.
export const RAIN_DROP_BANDS = [
  { min: 150, color: '#0029ff', text: '#ffffff', label: '150 mm or more' },
  { min: 100, color: '#1f5eff', text: '#ffffff', label: '100–150 mm' },
  { min: 50, color: '#4a6fa5', text: '#ffffff', label: '50–100 mm' },
  { min: 25, color: '#60a5fa', text: '#0f172a', label: '25–50 mm' },
  { min: 5, color: '#93c5fd', text: '#0f172a', label: '5–25 mm' },
  { min: 0.01, color: '#bfdbfe', text: '#0f172a', label: 'Under 5 mm' },
  { min: 0, color: '#eff6ff', text: '#0f172a', label: 'No rain' },
] as const;
export const rainDropBand = (mm: number) => RAIN_DROP_BANDS.find((b) => mm >= b.min) ?? RAIN_DROP_BANDS[6];
export const rainDropColor = (mm: number) => rainDropBand(mm).color;
// The two most vivid blues sit close together, so the heaviest totals also step up in size.
export const rainDropSize = (base: number, mm: number) => base + (mm >= 150 ? 4 : mm >= 100 ? 2 : 0);
// Dark outline inside a white halo: readable on both light and dark land, so it needs no theme.
const DROP_PATH = 'M12 2C12 2 4 10.5 4 15a8 8 0 0 0 16 0C20 10.5 12 2 12 2Z';
export const DROP_INK = '#0f172a';
export const DROP_HALO = '#ffffff';
const DROP_GLOW = '#38bdf8';
export const RAIN_PULSE_MM = 100;
export const rainDropSvg = (size: number, fill: string, pulse = false) =>
  `<svg ${pulse ? 'class="fw-drop-pulse" ' : ''}width="${size}" height="${size}" viewBox="0 0 24 24" style="display:block"><path d="${DROP_PATH}" fill="none" stroke="${DROP_HALO}" stroke-width="5"/><path d="${DROP_PATH}" fill="${fill}" stroke="${DROP_INK}" stroke-width="2"${fill === 'none' ? ' stroke-dasharray="4 3"' : ''}/></svg>`;
export const rainBand = (pct: number) => {
  const i = RAIN_BANDS.findIndex((b) => pct < b.max);
  return i === -1 ? RAIN_BANDS.length - 1 : i;
};

// UI tokens as CSS custom properties, set on the map container so panels follow the theme.
export function cssVars(p: Palette): Record<string, string> {
  return {
    '--fw-panel': p.ui.panel, '--fw-panel-border': p.ui.border, '--fw-panel-text': p.ui.text,
    '--fw-panel-muted': p.ui.muted, '--fw-accent': p.ui.accent, '--fw-panel-shadow': p.ui.shadow, '--fw-warn': p.ui.warn,
    '--fw-label': p.label, '--fw-label-halo': p.labelHalo, '--fw-water-label': p.waterLabel,
    '--fw-trend-bg': p.trendBadge.bg, '--fw-trend-border': p.trendBadge.border, '--fw-trend-glyph': p.trendBadge.glyph,
    '--fw-drop-ink': DROP_INK, '--fw-drop-halo': DROP_HALO, '--fw-drop-glow': DROP_GLOW,
    '--fw-pill-bg': p.pill.bg, '--fw-pill-text': p.pill.text, '--fw-pill-border': p.pill.border,
  };
}

// --- WCAG 2.x contrast (relative luminance) ---------------------------------
const channel = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const luminance = (hex: string) => {
  const [r, g, b] = (hex.replace('#', '').match(/\w\w/g) ?? []).map((x) => channel(parseInt(x, 16)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
export const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

/** Acceptance checks; returns a message per failure (empty = pass). */
export function paletteFailures(): string[] {
  const out: string[] = [];
  const need = (ok: boolean, msg: string) => { if (!ok) out.push(msg); };
  for (const [theme, p] of Object.entries(PALETTES)) {
    const r = contrast(p.label, p.land);
    need(r >= 4.5, `${theme}: place label vs land ${r.toFixed(2)} < 4.5`);
    // Flood markers only (normal and no-threshold dots are deliberately quiet). Their edge is the
    // dark stroke plus a white outer ring (gauges.ts shapeSvg); one of the two must stand off the land.
    for (const k of ['alert', 'minor', 'major'] as const) {
      const m = Math.max(contrast(p.status[k].stroke, p.land), contrast(MARKER_RING, p.land));
      need(m >= 3, `${theme}: ${k} marker edge vs land ${m.toFixed(2)} < 3`);
    }
    const w = contrast(p.ui.warn, p.ui.panel);
    need(w >= 4.5, `${theme}: warn text vs panel ${w.toFixed(2)} < 4.5`);
    const s = contrast(p.staleRing, p.land);
    need(s >= 3, `${theme}: stale ring vs land ${s.toFixed(2)} < 3`);
    p.rain.forEach((b, i) => {
      const m = Math.max(contrast(b.fill, p.land), contrast(b.border, p.land));
      need(m >= 3, `${theme}: rain ${RAIN_BANDS[i].label} badge vs land ${m.toFixed(2)} < 3`);
      const t = contrast(b.text, b.fill);
      need(t >= 4.5, `${theme}: rain ${RAIN_BANDS[i].label} text vs fill ${t.toFixed(2)} < 4.5`);
    });
    p.landslide.forEach((b, i) => {
      const m = Math.max(contrast(b.fill, p.land), contrast(b.border, p.land));
      need(m >= 3, `${theme}: landslide level ${i + 1} badge vs land ${m.toFixed(2)} < 3`);
      const t = contrast(b.text, b.fill);
      need(t >= 4.5, `${theme}: landslide level ${i + 1} text vs fill ${t.toFixed(2)} < 4.5`);
    });
    const ic = contrast(p.impact.stroke, p.land);
    need(ic >= 3, `${theme}: DMC impact circle edge vs land ${ic.toFixed(2)} < 3`);
    // Rain drops: the outline must stand off the land, filled or hollow (stale).
    const dropEdge = Math.max(contrast(DROP_INK, p.land), contrast(DROP_HALO, p.land));
    need(dropEdge >= 3, `${theme}: rain drop outline vs land ${dropEdge.toFixed(2)} < 3`);
    for (const b of RAIN_DROP_BANDS) need(contrast(b.text, b.color) >= 4.5, `${theme}: rain tag ${b.label} text ${contrast(b.text, b.color).toFixed(2)} < 4.5`);
    for (const [k, f] of Object.entries(p.facility)) {
      const m = contrast(f.fill, p.land);
      need(m >= 3, `${theme}: ${k} icon vs land ${m.toFixed(2)} < 3`);
      const g = contrast(f.glyph, f.fill);
      need(g >= 4.5, `${theme}: ${k} glyph vs fill ${g.toFixed(2)} < 4.5`);
    }
  }
  return out;
}
