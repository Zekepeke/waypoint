"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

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
    return (
      <div role="status" aria-live="polite" className="wp-body-sm" style={{ padding: "4rem 1rem", textAlign: "center" }}>
        Loading...
      </div>
    );
  }

  if (!profile) {
    // Signed in, but the profile fetch failed (backend unreachable).
    return (
      <div role="alert" style={{ padding: "4rem 1rem", textAlign: "center" }}>
        <p className="wp-alert">We couldn&apos;t load your profile. Check your connection and try again.</p>
        <button type="button" className="wp-button wp-button--primary wp-button--md" onClick={() => void refreshProfile()}>
          Retry
        </button>
      </div>
    );
  }

  return <>{children}</>;
}
