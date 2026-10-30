"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";

import PageSkeleton from "@/components/PageSkeleton";
import { Button } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, routes } from "@/lib/routes";

// The query string only changes on navigation, which re-renders the layout anyway.
const subscribeToNothing = () => () => {};
const readSearch = () => window.location.search;
const readNoSearch = () => null;

/**
 * Client-side route guard (Firebase auth lives in the browser, so there is no middleware).
 * Wrap a route segment's children in it from that segment's layout.tsx.
 *
 * `guestQueryParam` lets signed-out visitors through when the URL carries that query parameter (a public trip's
 * link): the page itself then sends them to log in if the backend refuses them.
 */
export default function RequireAuth({
  children,
  guestQueryParam,
}: {
  children: ReactNode;
  guestQueryParam?: string;
}) {
  const { firebaseUser, profile, loading, needsProfile, refreshProfile } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  // Read from window (not useSearchParams) so the layout needs no Suspense boundary; null on the server and
  // during hydration, so the first client render matches the server's.
  const search = useSyncExternalStore(subscribeToNothing, readSearch, readNoSearch);
  const guestAllowed =
    search === null ? null : Boolean(guestQueryParam && new URLSearchParams(search).get(guestQueryParam));

  useEffect(() => {
    if (loading || guestAllowed === null) return;
    if (!firebaseUser && guestAllowed) return;
    if (!firebaseUser) {
      const next = encodeURIComponent(pathname + window.location.search);
      router.replace(`${routes.login}?next=${next}`);
    } else if (needsProfile) {
      router.replace(completeProfileDestination(pathname + window.location.search));
    }
  }, [loading, guestAllowed, firebaseUser, needsProfile, pathname, router]);

  if (!loading && !firebaseUser && guestAllowed) {
    return <>{children}</>;
  }

  if (loading || !firebaseUser || needsProfile) {
    return <PageSkeleton />;
  }

  if (!profile) {
    // Signed in, but the profile fetch failed (backend unreachable).
    return (
      <div role="alert" className="wp-container wp-container--narrow" style={{ paddingBlock: "var(--space-12)" }}>
        <div className="wp-state" style={{ display: "grid", gap: "var(--space-4)", justifyItems: "center" }}>
          <p className="wp-body">We couldn&apos;t load your profile. Check your connection and try again.</p>
          <Button onClick={() => void refreshProfile()}>Retry</Button>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
