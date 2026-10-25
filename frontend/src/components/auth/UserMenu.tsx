"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import GoogleLogo from "@/components/auth/GoogleLogo";
import { useAuth } from "@/context/AuthContext";
import { authProviderLabel } from "@/lib/api";
import { routes } from "@/lib/routes";

interface UserMenuProps {
  /** Applied to the wrapper. Styling is left to the caller so each page can match its own header. */
  className?: string;
  usernameClassName?: string;
  buttonClassName?: string;
  myTripsClassName?: string;
  /** The My Trips link; the app nav has its own, so it turns this off. */
  showMyTrips?: boolean;
}

/** Username plus a Log out button. Renders nothing while auth is loading or when signed out. */
export default function UserMenu({ className, usernameClassName, buttonClassName, myTripsClassName, showMyTrips = true }: UserMenuProps) {
  const router = useRouter();
  const { firebaseUser, profile, loading, logout } = useAuth();
  const [loggingOut, setLoggingOut] = useState(false);

  if (loading || !firebaseUser) return null;

  async function onLogout() {
    setLoggingOut(true);
    try {
      await logout();
      router.replace(routes.landing);
    } finally {
      setLoggingOut(false);
    }
  }

  return (
    <div className={`flex items-center gap-3${className ? ` ${className}` : ""}`}>
      {showMyTrips && (
        <Link
          href={routes.myTrips}
          className={myTripsClassName ?? buttonClassName ?? "text-xs sm:text-sm font-medium text-stone-700 hover:text-stone-900"}
        >
          My Trips
        </Link>
      )}
      {profile && (
        <Link
          href={routes.profile}
          className={`inline-flex items-center gap-1.5 hover:underline transition-opacity hover:opacity-80${usernameClassName ? ` ${usernameClassName}` : ""}`}
          title={`Profile & Preferences (${authProviderLabel(profile.authProvider)})`}
        >
          {profile.authProvider === "google.com" && <GoogleLogo size={14} />}
          {profile.username}
          <span className="sr-only">{`Signed in with ${authProviderLabel(profile.authProvider)}`}</span>
        </Link>
      )}
      <button type="button" className={buttonClassName} disabled={loggingOut} onClick={() => void onLogout()}>
        Log out
      </button>
    </div>
  );
}
