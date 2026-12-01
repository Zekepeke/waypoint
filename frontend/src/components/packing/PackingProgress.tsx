import type { Progress } from "@/lib/packing";

function Bar({ label, progress }: { label: string; progress: Progress }) {
  const pct = progress.total === 0 ? 0 : Math.round((progress.packed / progress.total) * 100);
  return (
    <div className="wp-stat">
      <span className="wp-stat-label">{label}</span>
      <span className="flex items-baseline gap-2">
        <span className="wp-stat-value">{pct}%</span>
        <span className="text-sm text-muted">
          {progress.packed} of {progress.total} packed
        </span>
      </span>
      <div
        className="mt-1 h-2 rounded-full bg-surface-muted overflow-hidden"
        role="progressbar"
        aria-label={`${label}: ${progress.packed} of ${progress.total} packed`}
        aria-valuemin={0}
        aria-valuemax={progress.total}
        aria-valuenow={progress.packed}
      >
        <div
          className={`h-full rounded-full transition-[width] duration-300 ${pct === 100 ? "bg-(--color-success)" : "bg-amber"}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

/** "X of Y packed" for the signed-in member, and for the whole group when there's more than one of them. */
export default function PackingProgress({ mine, group, memberCount }: { mine: Progress; group: Progress; memberCount: number }) {
  return (
    <section className={`grid gap-3 ${memberCount > 1 ? "sm:grid-cols-2" : ""}`} aria-label="Packing progress">
      <Bar label="Your packing" progress={mine} />
      {memberCount > 1 && <Bar label={`Whole group (${memberCount})`} progress={group} />}
    </section>
  );
}
