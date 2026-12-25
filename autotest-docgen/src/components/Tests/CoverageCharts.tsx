/**
 * components/Tests/CoverageCharts.tsx
 * Small, dependency-free SVG / CSS chart pieces for coverage data.
 * Shared by the project coverage dashboard (CoverageHistoryView) and, later, the reviewer coverage tab.
 *
 * Rules kept from the original chart:
 *  - null is "—" and leaves a gap (never drawn as 0)
 *  - status / direction is always also text or a symbol, not colour alone
 *  - time always runs left to right (charts are forced dir="ltr"), even in the Arabic UI
 */
import React from 'react';
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react';
import type { CoverageCompareFile, CoverageFileEntry, CoveragePoint } from '../../types/coverageHistory';

export const DASH = '—';
/** a file / project at or above this is "good"; below it counts as "below target" */
export const COVERAGE_TARGET = 80;
/** below this the bar is red */
export const COVERAGE_LOW = 50;

export type CoverageMetric = 'line' | 'branch';

export const pct = (v: number | null | undefined): string => (v === null || v === undefined ? DASH : `${v.toFixed(1)}%`);
export const signed = (v: number | null | undefined): string =>
  v === null || v === undefined ? DASH : `${v > 0 ? '+' : ''}${v.toFixed(1)}`;

export type Tone = 'ok' | 'warn' | 'bad' | 'none';
export const coverageTone = (v: number | null | undefined): Tone => {
  if (v === null || v === undefined) return 'none';
  if (v >= COVERAGE_TARGET) return 'ok';
  if (v >= COVERAGE_LOW) return 'warn';
  return 'bad';
};

export const pickMetric = (o: { line_pct: number | null; branch_pct: number | null }, m: CoverageMetric): number | null =>
  m === 'line' ? o.line_pct : o.branch_pct;

/** Oldest first. The API order is not relied on for "latest" / "previous". */
export const sortByTime = (points: CoveragePoint[]): CoveragePoint[] =>
  [...points].sort((a, b) => {
    const ta = Date.parse(a.timestamp);
    const tb = Date.parse(b.timestamp);
    if (Number.isNaN(ta) || Number.isNaN(tb) || ta === tb) return a.version - b.version;
    return ta - tb;
  });

// ── KPI card ────────────────────────────────────────────────────────────────
export const KpiCard: React.FC<{
  label: string;
  value: string;
  tone?: Tone;
  hint?: React.ReactNode;
}> = ({ label, value, tone = 'none', hint }) => (
  <div className={`tp-kpi tp-kpi--${tone}`}>
    <span className="tp-kpi-label">{label}</span>
    <strong className="tp-kpi-value">{value}</strong>
    {hint !== undefined && <span className="tp-kpi-hint">{hint}</span>}
  </div>
);

/** "▲ +2.1 pp" / "▼ −3.0 pp" / "= 0.0 pp"; "—" when either side is unknown */
export const DeltaBadge: React.FC<{ delta: number | null; unit: string }> = ({ delta, unit }) => {
  if (delta === null) return <span className="tp-delta tp-delta--none">{DASH}</span>;
  const rounded = Math.round(delta * 10) / 10;
  if (rounded === 0) {
    return <span className="tp-delta tp-delta--same"><Minus size={13} aria-hidden="true" /> 0.0 {unit}</span>;
  }
  const up = rounded > 0;
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={`tp-delta ${up ? 'tp-delta--up' : 'tp-delta--down'}`}>
      <Icon size={13} aria-hidden="true" /> {signed(rounded)} {unit}
    </span>
  );
};

// ── trend chart (area + lines, clickable versions) ──────────────────────────
const W = 560;
const H = 230;
const PAD = { l: 38, r: 16, t: 14, b: 28 };

export const TrendChart: React.FC<{
  /** oldest first */
  points: CoveragePoint[];
  selectedId: string | null;
  onSelect?: (id: string) => void;
  lineLabel: string;
  branchLabel: string;
  targetLabel: string;
  ariaLabel: string;
}> = ({ points, selectedId, onSelect, lineLabel, branchLabel, targetLabel, ariaLabel }) => {
  const innerW = W - PAD.l - PAD.r;
  const innerH = H - PAD.t - PAD.b;
  const baseY = PAD.t + innerH;
  const x = (i: number) => PAD.l + (points.length === 1 ? innerW / 2 : (i / (points.length - 1)) * innerW);
  const y = (v: number) => PAD.t + (1 - Math.max(0, Math.min(100, v)) / 100) * innerH;

  /** one entry per uninterrupted run of non-null values (a null leaves a gap) */
  const segments = (pick: (p: CoveragePoint) => number | null) => {
    const out: Array<Array<{ i: number; v: number }>> = [];
    let cur: Array<{ i: number; v: number }> = [];
    points.forEach((p, i) => {
      const v = pick(p);
      if (v === null) {
        if (cur.length) out.push(cur);
        cur = [];
      } else cur.push({ i, v });
    });
    if (cur.length) out.push(cur);
    return out;
  };
  const linePath = (seg: Array<{ i: number; v: number }>) =>
    seg.map((s, k) => `${k === 0 ? 'M' : 'L'}${x(s.i).toFixed(1)},${y(s.v).toFixed(1)}`).join(' ');
  const areaPath = (seg: Array<{ i: number; v: number }>) =>
    `${linePath(seg)} L${x(seg[seg.length - 1].i).toFixed(1)},${baseY} L${x(seg[0].i).toFixed(1)},${baseY} Z`;

  const lineSegs = segments((p) => p.line_pct);
  const branchSegs = segments((p) => p.branch_pct);
  const bandW = Math.max(16, innerW / Math.max(points.length, 1));
  // with many versions only some labels fit under the axis
  const labelEvery = Math.max(1, Math.ceil(points.length / 12));

  return (
    <svg className="tp-cov-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={ariaLabel} style={{ direction: 'ltr' }}>
      {[0, 25, 50, 75, 100].map((g) => (
        <g key={g}>
          <line x1={PAD.l} x2={W - PAD.r} y1={y(g)} y2={y(g)} className="tp-cov-grid" />
          <text x={PAD.l - 6} y={y(g) + 4} textAnchor="end" className="tp-cov-axis">{g}</text>
        </g>
      ))}

      <line x1={PAD.l} x2={W - PAD.r} y1={y(COVERAGE_TARGET)} y2={y(COVERAGE_TARGET)} className="tp-cov-target" />
      <text x={W - PAD.r} y={y(COVERAGE_TARGET) - 4} textAnchor="end" className="tp-cov-target-label">{targetLabel}</text>

      {lineSegs.map((seg, k) => seg.length > 1 && <path key={`la${k}`} d={areaPath(seg)} className="tp-cov-area tp-cov-area--line" />)}
      {lineSegs.map((seg, k) => <path key={`ll${k}`} d={linePath(seg)} className="tp-cov-line tp-cov-line--line" fill="none" />)}
      {branchSegs.map((seg, k) => <path key={`bl${k}`} d={linePath(seg)} className="tp-cov-line tp-cov-line--branch" fill="none" strokeDasharray="6 4" />)}

      {points.map((p, i) => (
        <g key={p.snapshot_id}>
          {p.line_pct !== null && (
            <circle cx={x(i)} cy={y(p.line_pct)} r={selectedId === p.snapshot_id ? 5.5 : 3.8} className="tp-cov-dot tp-cov-dot--line">
              <title>{`v${p.version} · ${lineLabel}: ${pct(p.line_pct)}`}</title>
            </circle>
          )}
          {p.branch_pct !== null && (
            <rect x={x(i) - 3.5} y={y(p.branch_pct) - 3.5} width={7} height={7} className="tp-cov-dot tp-cov-dot--branch">
              <title>{`v${p.version} · ${branchLabel}: ${pct(p.branch_pct)}`}</title>
            </rect>
          )}
          {onSelect && (
            <rect
              x={x(i) - bandW / 2}
              y={PAD.t}
              width={bandW}
              height={innerH}
              className={`tp-cov-hit ${selectedId === p.snapshot_id ? 'is-selected' : ''}`}
              onClick={() => onSelect(p.snapshot_id)}
            />
          )}
          {(i % labelEvery === 0 || i === points.length - 1) && (
            <text x={x(i)} y={H - 9} textAnchor="middle" className="tp-cov-axis">{`v${p.version}`}</text>
          )}
        </g>
      ))}
    </svg>
  );
};

// ── tiny trend line for tables (reviewer) ───────────────────────────────────
export const Sparkline: React.FC<{ values: Array<number | null>; width?: number; height?: number; ariaLabel?: string }> = ({
  values,
  width = 84,
  height = 26,
  ariaLabel,
}) => {
  const real = values.filter((v): v is number => v !== null);
  if (real.length === 0) return <span className="tp-dash">{DASH}</span>;
  const pad = 3;
  const x = (i: number) => pad + (values.length === 1 ? (width - 2 * pad) / 2 : (i / (values.length - 1)) * (width - 2 * pad));
  const y = (v: number) => pad + (1 - Math.max(0, Math.min(100, v)) / 100) * (height - 2 * pad);
  let d = '';
  let pen = false;
  values.forEach((v, i) => {
    if (v === null) { pen = false; return; }
    d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
    pen = true;
  });
  const lastIdx = values.length - 1 - [...values].reverse().findIndex((v) => v !== null);
  const last = values[lastIdx] as number;
  return (
    <svg className="tp-spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={ariaLabel} style={{ direction: 'ltr' }}>
      <path d={d.trim()} className="tp-spark-line" fill="none" />
      <circle cx={x(lastIdx)} cy={y(last)} r={2.6} className={`tp-spark-dot tp-spark-dot--${coverageTone(last)}`} />
    </svg>
  );
};

// ── horizontal bars: coverage of every file in one snapshot ─────────────────
export const FileBars: React.FC<{
  files: CoverageFileEntry[];
  metric: CoverageMetric;
  unmeasuredLabel: string;
}> = ({ files, metric, unmeasuredLabel }) => {
  // weakest first (that is what needs attention); unmeasured files go last
  const rows = [...files].sort((a, b) => {
    const va = pickMetric(a, metric);
    const vb = pickMetric(b, metric);
    if (va === null && vb === null) return a.path.localeCompare(b.path);
    if (va === null) return 1;
    if (vb === null) return -1;
    return va - vb || a.path.localeCompare(b.path);
  });
  return (
    <ul className="tp-bars">
      {rows.map((f) => {
        const v = pickMetric(f, metric);
        const tone = coverageTone(v);
        return (
          <li key={f.path} className="tp-bar-row">
            <span className="tp-bar-name tp-filepath" title={f.path}>{f.path}</span>
            <span className="tp-bar-track" role="img" aria-label={`${f.path}: ${v === null ? unmeasuredLabel : pct(v)}`}>
              {v !== null && <span className={`tp-bar-fill tp-bar-fill--${tone}`} style={{ width: `${Math.max(0, Math.min(100, v))}%` }} />}
              <span className="tp-bar-mark" style={{ insetInlineStart: `${COVERAGE_TARGET}%` }} aria-hidden="true" />
            </span>
            <span className={`tp-bar-val tp-bar-val--${tone}`}>{v === null ? unmeasuredLabel : pct(v)}</span>
          </li>
        );
      })}
    </ul>
  );
};

// ── diverging bars: per-file change between two snapshots ───────────────────
export const DeltaBars: React.FC<{
  files: CoverageCompareFile[];
  metric: CoverageMetric;
  statusLabel: (status: string) => string;
}> = ({ files, metric, statusLabel }) => {
  const dv = (f: CoverageCompareFile) => (metric === 'line' ? f.line_delta : f.branch_delta);
  const maxAbs = files.reduce((m, f) => Math.max(m, Math.abs(dv(f) ?? 0)), 0);
  const scale = Math.max(5, Math.ceil(maxAbs / 5) * 5); // symmetric axis, at least ±5 pp
  const rows = [...files].sort((a, b) => (dv(a) ?? 0) - (dv(b) ?? 0) || a.path.localeCompare(b.path));
  return (
    <ul className="tp-deltabars" dir="ltr">
      {rows.map((f) => {
        const v = dv(f);
        const half = v === null ? 0 : Math.min(50, (Math.abs(v) / scale) * 50);
        const dir = v === null || v === 0 ? 'zero' : v > 0 ? 'pos' : 'neg';
        return (
          <li key={f.path} className="tp-delta-row">
            <span className="tp-bar-name tp-filepath" title={f.path}>{f.path}</span>
            <span className="tp-delta-track" aria-hidden="true">
              <span className="tp-delta-axis" />
              {v !== null && v !== 0 && (
                <span
                  className={`tp-delta-fill tp-delta-fill--${dir}`}
                  style={dir === 'pos' ? { left: '50%', width: `${half}%` } : { right: '50%', width: `${half}%` }}
                />
              )}
            </span>
            <span className={`tp-delta-val tp-delta-val--${dir}`}>
              {v === null ? statusLabel(String(f.status)) : `${signed(v)} (${statusLabel(String(f.status))})`}
            </span>
          </li>
        );
      })}
    </ul>
  );
};
