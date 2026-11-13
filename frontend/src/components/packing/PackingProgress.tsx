import type { Progress } from "@/lib/packing";

function Bar({ label, progress, emphasis }: { label: string; progress: Progress; emphasis?: boolean }) {
  const pct = progress.total === 0 ? 0 : Math.round((progress.packed / progress.total) * 100);
  return (
    <div className="flex-1 min-w-[12rem]">
      <div className="flex items-baseline justify-between gap-3">
        <p className="wp-label text-muted">{label}</p>
        <p className={emphasis ? "font-display text-lg font-bold text-ink" : "text-sm font-semibold text-ink"}>
          {progress.packed} of {progress.total} packed
        </p>
      </div>
      <div
        className="mt-2 h-2 rounded-full bg-surface-muted overflow-hidden"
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
    <section className="rounded-xl border border-border bg-panel p-4 sm:p-5 flex flex-wrap gap-x-8 gap-y-4" aria-label="Packing progress">
      <Bar label="Your packing" progress={mine} emphasis />
      {memberCount > 1 && <Bar label={`Whole group (${memberCount})`} progress={group} />}
    </section>
  );
}
