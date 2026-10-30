"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, type ReactNode } from "react";

import PageSkeleton from "@/components/PageSkeleton";
import { Button } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, routes } from "@/lib/routes";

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
  if (!guestQueryParam) return <AuthGate guestAllowed={false}>{children}</AuthGate>;
  // useSearchParams needs a Suspense boundary in production builds; only routes that let guests in pay for it.
  return (
    <Suspense fallback={<PageSkeleton />}>
      <GuestParamGate param={guestQueryParam}>{children}</GuestParamGate>
    </Suspense>
  );
}

/**
 * Reads the query from the router, not window.location: on an in-app link (Browse Trips, the landing shelf) the new
 * page renders before the address bar changes, so window.location still holds the previous page's query.
 */
function GuestParamGate({ param, children }: { param: string; children: ReactNode }) {
  const searchParams = useSearchParams();
  return (
    <AuthGate guestAllowed={Boolean(searchParams.get(param))} search={searchParams.toString()}>
      {children}
    </AuthGate>
  );
}

function AuthGate({
  children,
  guestAllowed,
  search,
}: {
  children: ReactNode;
  guestAllowed: boolean;
  /** The page's query, when the router gave it; otherwise read from the address bar. */
  search?: string;
}) {
  const { firebaseUser, profile, loading, needsProfile, refreshProfile } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (loading) return;
    if (!firebaseUser && guestAllowed) return;
    const query = search === undefined ? window.location.search : search ? `?${search}` : "";
    if (!firebaseUser) {
      const next = encodeURIComponent(pathname + query);
      router.replace(`${routes.login}?next=${next}`);
    } else if (needsProfile) {
      router.replace(completeProfileDestination(pathname + query));
    }
  }, [loading, guestAllowed, search, firebaseUser, needsProfile, pathname, router]);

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
