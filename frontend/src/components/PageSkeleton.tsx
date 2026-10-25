/** Placeholder shown while auth resolves, so the page does not flash blank or jump when content arrives. */
export default function PageSkeleton() {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className="wp-container wp-container--narrow"
      style={{ paddingBlock: "var(--space-12)", display: "grid", gap: "var(--space-4)" }}
    >
      <span className="sr-only">Loading...</span>
      <div className="wp-skeleton" style={{ height: "2.5rem", width: "50%" }} />
      <div className="wp-skeleton" style={{ height: "1rem", width: "75%" }} />
      <div className="wp-skeleton" style={{ height: "16rem", borderRadius: "var(--radius-md)" }} />
    </div>
  );
}
