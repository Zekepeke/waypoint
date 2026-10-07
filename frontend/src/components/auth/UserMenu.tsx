"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { useAuth } from "@/context/AuthContext";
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
      {profile && <span className={usernameClassName}>{profile.username}</span>}
      <button type="button" className={buttonClassName} disabled={loggingOut} onClick={() => void onLogout()}>
        Log out
      </button>
    </div>
  );
}
