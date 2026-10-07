"use client";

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
}

/** Username plus a Log out button. Renders nothing while auth is loading or when signed out. */
export default function UserMenu({ className, usernameClassName, buttonClassName }: UserMenuProps) {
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
      {profile && (
        <span
          className={`inline-flex items-center gap-1.5${usernameClassName ? ` ${usernameClassName}` : ""}`}
          title={`Signed in with ${authProviderLabel(profile.authProvider)}`}
        >
          {profile.authProvider === "google.com" && <GoogleLogo size={14} />}
          {profile.username}
          <span className="sr-only">{`Signed in with ${authProviderLabel(profile.authProvider)}`}</span>
        </span>
      )}
      <button type="button" className={buttonClassName} disabled={loggingOut} onClick={() => void onLogout()}>
        Log out
      </button>
    </div>
  );
}
