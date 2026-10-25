"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import PageSkeleton from "@/components/PageSkeleton";
import { Button } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { completeProfileDestination, routes } from "@/lib/routes";

/**
 * Client-side route guard (Firebase auth lives in the browser, so there is no middleware).
 * Wrap a route segment's children in it from that segment's layout.tsx.
 */
export default function RequireAuth({ children }: { children: ReactNode }) {
  const { firebaseUser, profile, loading, needsProfile, refreshProfile } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (loading) return;
    if (!firebaseUser) {
      const next = encodeURIComponent(pathname + window.location.search);
      router.replace(`${routes.login}?next=${next}`);
    } else if (needsProfile) {
      router.replace(completeProfileDestination(pathname + window.location.search));
    }
  }, [loading, firebaseUser, needsProfile, pathname, router]);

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
