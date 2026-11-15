"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import GoogleLogo from "@/components/auth/GoogleLogo";
import { useAuth } from "@/context/AuthContext";
import { authProviderLabel } from "@/lib/api";
import { useCachedProfile } from "@/lib/authHint";
import { routes } from "@/lib/routes";

/** The profile page's tabs, which hold everything that used to sit under Settings. */
const PROFILE_LINKS = [
  { label: "Account & username", href: routes.profile },
  { label: "Trip preferences", href: `${routes.profile}?tab=preferences` },
  { label: "Password & security", href: `${routes.profile}?tab=password` },
];

interface AccountMenuProps {
  /**
   * `dropdown`: an avatar and username button that opens the account menu (the desktop nav).
   * `inline`: the same identity with its links laid out flat (inside the mobile menu).
   */
  variant?: "dropdown" | "inline";
}

const CHEVRON = (
  <svg className="wp-account-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 9l6 6 6-6" />
  </svg>
);

/** The profile photo, or the username's first letter on a sun disc. */
function Avatar({ name, src }: { name: string; src: string | null }) {
  return src ? (
    // eslint-disable-next-line @next/next/no-img-element -- profile photos come from any host, so next/image's allowlist does not fit.
    <img className="wp-avatar wp-account-avatar" src={src} alt="" referrerPolicy="no-referrer" />
  ) : (
    <span className="wp-avatar wp-account-avatar" aria-hidden="true">
      {name.charAt(0).toUpperCase()}
    </span>
  );
}

/**
 * Who is signed in, with their profile link and Log out. Renders nothing when signed out. While auth is loading it
 * shows this browser's last signed-in profile (lib/authHint), or a placeholder chip before that is read, so the nav
 * never waits on the network to draw it (SiteHeader decides whether it's visible).
 */
export default function AccountMenu({ variant = "dropdown" }: AccountMenuProps) {
  const router = useRouter();
  const pathname = usePathname();
  const { firebaseUser, profile: liveProfile, loading, logout } = useAuth();
  const cachedProfile = useCachedProfile();
  const [loggingOut, setLoggingOut] = useState(false);
  // Remember which path the menu was opened on, so navigating closes it without an effect.
  const [openPath, setOpenPath] = useState<string | null>(null);
  const open = openPath === pathname;
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      setOpenPath(null);
      triggerRef.current?.focus();
    }
    function onPointerDown(e: PointerEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpenPath(null);
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  if (!loading && !firebaseUser) return null;
  // Firebase's own answer wins; until then, the profile saved from the last visit.
  const profile = liveProfile ?? (loading ? cachedProfile : null);

  async function onLogout() {
    setLoggingOut(true);
    try {
      await logout();
      router.replace(routes.landing);
    } finally {
      setLoggingOut(false);
    }
  }

  if (!profile && !firebaseUser) {
    // Nothing known yet (the server render, or a browser with no saved sign-in): hold the chip's place.
    return variant === "inline" ? null : (
      <div className="wp-account" aria-hidden="true">
        <span className="wp-account-trigger">
          <span className="wp-avatar wp-account-avatar wp-skeleton" />
          <span className="wp-skeleton wp-account-placeholder-name" />
        </span>
      </div>
    );
  }

  // Until the profile loads (or if the backend is unreachable), fall back to the sign-in name, never a full email.
  const name = profile?.username ?? firebaseUser?.displayName ?? firebaseUser?.email?.split("@")[0] ?? "Account";
  const onProfile = pathname === routes.profile;
  const photo = profile?.profilePictureUrl ?? firebaseUser?.photoURL ?? null;
  const provider = profile ? authProviderLabel(profile.authProvider) : null;

  const identity = (
    <div className="wp-account-identity">
      <Avatar name={name} src={photo} />
      <div className="wp-account-who">
        <span className="wp-label">Signed in as</span>
        <span className="wp-account-name">{name}</span>
        {provider && (
          <span className="wp-meta wp-account-provider">
            {profile?.authProvider === "google.com" && <GoogleLogo size={12} />}
            with {provider}
          </span>
        )}
      </div>
    </div>
  );

  const actions = (
    <>
      {PROFILE_LINKS.map((link) => (
        <Link key={link.href} className="wp-dropdown-item wp-account-item" href={link.href} onClick={() => setOpenPath(null)}>
          {link.label}
        </Link>
      ))}
      <button
        type="button"
        className="wp-dropdown-item wp-account-item wp-account-logout"
        disabled={loggingOut}
        onClick={() => void onLogout()}
      >
        {loggingOut ? "Logging out..." : "Log out"}
      </button>
    </>
  );

  if (variant === "inline") {
    return (
      <div className="wp-account wp-account--inline">
        {identity}
        <div className="wp-account-actions">{actions}</div>
      </div>
    );
  }

  return (
    <div className="wp-account" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className="wp-account-trigger"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={`Account: ${name}`}
        aria-current={onProfile ? "page" : undefined}
        onClick={() => setOpenPath(open ? null : pathname)}
      >
        <Avatar name={name} src={photo} />
        <span className="wp-account-trigger-name">{name}</span>
        {CHEVRON}
      </button>
      <div id={menuId} className="wp-dropdown wp-account-menu" hidden={!open}>
        {identity}
        <div className="wp-account-actions">{actions}</div>
      </div>
    </div>
  );
}
