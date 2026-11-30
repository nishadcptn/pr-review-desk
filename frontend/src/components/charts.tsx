import { useState } from "react";
import { Link } from "react-router-dom";
import type { DailyStats, RepoStats } from "../api";
import { formatCost } from "../format";
import { cx } from "./ui";

// Small dependency-free charts for the Overview. Every chart shows its numbers in text
// too (legend, labels or tooltip), so nothing relies on color alone.

const METRICS = {
  reviews: { label: "Reviews", format: (n: number) => String(n) },
  findings: { label: "Findings", format: (n: number) => String(n) },
  cost: { label: "Usage", format: (n: number) => formatCost(n) },
} as const;
type Metric = keyof typeof METRICS;

function niceMax(n: number) {
  if (n <= 0) return 1;
  const step = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 2.5, 5, 10].map((m) => m * step).find((v) => v >= n) ?? n;
}

function dayLabel(day: string, opts: Intl.DateTimeFormatOptions) {
  return new Date(`${day}T00:00:00`).toLocaleDateString(undefined, opts);
}

/** Column chart of one metric per day, with a switch between metrics and a hover tooltip. */
export function DailyChart({ daily }: { daily: DailyStats[] }) {
  const [metric, setMetric] = useState<Metric>("reviews");
  const [hover, setHover] = useState<number | null>(null);
  const values = daily.map((d) => d[metric]);
  const max = niceMax(Math.max(...values));
  const total = values.reduce((a, b) => a + b, 0);
  const m = METRICS[metric];
  const h = hover != null ? daily[hover] : null;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-2xl font-semibold tracking-tight tabular-nums">{m.format(total)}</div>
          <div className="text-xs text-muted">
            {m.label.toLowerCase()}, last {daily.length} days
          </div>
        </div>
        <div className="flex h-8 rounded-lg border border-border bg-panel p-0.5">
          {(Object.keys(METRICS) as Metric[]).map((k) => (
            <button
              key={k}
              onClick={() => setMetric(k)}
              className={cx("rounded-md px-2.5 text-[13px] transition", metric === k ? "bg-subtle font-medium text-fg" : "text-muted hover:text-fg")}
            >
              {METRICS[k].label}
            </button>
          ))}
        </div>
      </div>

      <div className="relative">
        {/* Gridlines and y labels */}
        <div className="pointer-events-none absolute inset-x-0 top-0 h-40">
          {[1, 0.5, 0].map((f) => (
            <div key={f} className="absolute inset-x-0 flex items-center gap-2" style={{ top: `${(1 - f) * 100}%` }}>
              <span className="w-9 -translate-y-1/2 text-right text-[10px] text-muted tabular-nums">{m.format(+(max * f).toFixed(2))}</span>
              <span className={cx("-translate-y-1/2 flex-1 border-t", f === 0 ? "border-border" : "border-dashed border-border/70")} />
            </div>
          ))}
        </div>

        <div className="ml-11 flex h-40 items-end gap-[2px]" onMouseLeave={() => setHover(null)}>
          {daily.map((d, i) => {
            const v = d[metric];
            return (
              <div key={d.day} className="flex h-full flex-1 items-end" onMouseEnter={() => setHover(i)}>
                <div
                  className={cx("w-full rounded-t-[4px] transition-colors", hover === i ? "bg-accent" : "bg-accent/70", v === 0 && "opacity-0")}
                  style={{ height: `${Math.max(v ? 2 : 0, (v / max) * 100)}%` }}
                />
              </div>
            );
          })}
        </div>

        {h && hover != null && (
          <div
            className="pointer-events-none absolute top-0 z-10 w-40 -translate-x-1/2 rounded-lg border border-border bg-panel px-3 py-2 text-xs shadow-lg"
            style={{ left: `calc(2.75rem + (100% - 2.75rem) * ${(hover + 0.5) / daily.length})` }}
          >
            <div className="mb-1 font-medium">{dayLabel(h.day, { weekday: "short", month: "short", day: "numeric" })}</div>
            <Row label="Reviews" value={String(h.reviews)} strong={metric === "reviews"} />
            <Row label="Findings" value={String(h.findings)} strong={metric === "findings"} />
            <Row label="Usage" value={formatCost(h.cost)} strong={metric === "cost"} />
            {h.failed > 0 && <Row label="Failed" value={String(h.failed)} />}
          </div>
        )}

        <div className="mt-1.5 ml-11 flex text-[10px] text-muted">
          {daily.map((d, i) => (
            <span key={d.day} className="flex-1 text-center">
              {i === 0 || i === daily.length - 1 || i % 7 === (daily.length - 1) % 7 ? dayLabel(d.day, { month: "short", day: "numeric" }) : ""}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={cx("flex justify-between gap-3", strong ? "font-medium text-fg" : "text-muted")}>
      <span>{label}</span>
      <span className="tabular-nums">{value}</span>
    </div>
  );
}

export interface Segment {
  key: string;
  label: string;
  value: number;
  className: string;
}

/** One horizontal bar split into parts, with a legend that carries the numbers. */
export function StackedBar({ segments, empty }: { segments: Segment[]; empty: string }) {
  const total = segments.reduce((a, s) => a + s.value, 0);
  if (!total) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <div>
      <div className="flex h-3 gap-[2px] overflow-hidden rounded-full">
        {segments
          .filter((s) => s.value > 0)
          .map((s) => (
            <div
              key={s.key}
              className={cx("h-full first:rounded-l-full last:rounded-r-full", s.className)}
              style={{ width: `${(s.value / total) * 100}%` }}
              title={`${s.label}: ${s.value} (${Math.round((s.value / total) * 100)}%)`}
            />
          ))}
      </div>
      <ul className="mt-3 grid grid-cols-3 gap-2">
        {segments.map((s) => (
          <li key={s.key} className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs text-muted">
              <span className={cx("size-2 shrink-0 rounded-full", s.className)} />
              <span className="truncate">{s.label}</span>
            </div>
            <div className="mt-0.5 text-sm font-semibold tabular-nums">
              {s.value}
              <span className="ml-1 text-xs font-normal text-muted">{Math.round((s.value / total) * 100)}%</span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Pending findings per repository; each row opens that repo's pull requests that need a decision. */
export function RepoBars({ repos }: { repos: RepoStats[] }) {
  const max = Math.max(1, ...repos.map((r) => r.pending));
  if (!repos.length) return <p className="text-sm text-muted">No repositories watched yet.</p>;
  return (
    <ul className="space-y-1">
      {repos.map((r) => (
        <li key={r.id}>
          <Link
            to={`/pulls?repo=${r.id}&filter=pending`}
            className="group -mx-2 block rounded-lg px-2 py-1.5 hover:bg-subtle"
            title={`${r.full_name}: ${r.pending} pending, ${r.posted} posted, ${r.open_prs} open PRs`}
          >
            <div className="mb-1 flex items-baseline justify-between gap-3 text-xs">
              <span className="truncate font-medium group-hover:text-accent">{r.full_name.split("/")[1]}</span>
              <span className="shrink-0 text-muted tabular-nums">
                <span className="font-semibold text-fg">{r.pending}</span> pending · {r.open_prs} open
              </span>
            </div>
            <div className="h-2 rounded-full bg-subtle">
              <div className="h-full rounded-full bg-accent/70 group-hover:bg-accent" style={{ width: `${(r.pending / max) * 100}%` }} />
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}
