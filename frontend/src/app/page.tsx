import Link from "next/link";

export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-6 bg-ground text-ink">
      <div className="w-full max-w-xs flex flex-col items-center gap-6 text-center">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded bg-amber flex items-center justify-center text-white">
            <svg width="18" height="18" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="6" r="3" fill="currentColor" />
              <path d="M8 9C5 12 3 14 3 14l5-3 5 3s-2-2-5-5Z" fill="currentColor" />
            </svg>
          </div>
          <h1 className="font-display text-2xl font-bold">Waypoint</h1>
        </div>

        <div className="flex flex-col w-full gap-3">
          <Link
            href="/trip-planning"
            className="w-full rounded-xl bg-amber px-4 py-3 text-sm font-semibold text-white shadow-sm hover:opacity-90 transition-opacity"
          >
            Trip Planning
          </Link>

          <Link
            href="/register"
            className="w-full rounded-xl border border-border bg-panel px-4 py-3 text-sm font-semibold text-ink shadow-sm hover:border-amber transition-colors"
          >
            Register
          </Link>

          <Link
            href="/trips"
            className="w-full rounded-xl border border-border bg-panel px-4 py-3 text-sm font-semibold text-ink shadow-sm hover:border-amber transition-colors"
          >
            My Trips
          </Link>
        </div>
      </div>
    </main>
  );
}
