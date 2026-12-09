"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import AccountMenu from "@/components/auth/AccountMenu";
import Logo from "@/components/Logo";
import { useAuth } from "@/context/AuthContext";
import { clearInvites, refreshInvites, useInvites } from "@/lib/invites";
import { warmBrowseTab } from "@/lib/browseLoaders";
import { prefetchTripList } from "@/lib/myTripsCache";
import { routes } from "@/lib/routes";

interface NavItem {
  label: string;
  href: string;
  /** True when the current path belongs to this item. */
  isActive: (pathname: string) => boolean;
}

// Settings live in the account menu (AccountMenu), alongside the rest of the profile.
const APP_LINKS: NavItem[] = [
  { label: "Home", href: routes.landing, isActive: (p) => p === routes.landing },
  // A trip's planner belongs to My Trips, where it's opened from.
  { label: "My Trips", href: routes.myTrips, isActive: (p) => p === routes.myTrips || p === "/trip-planning" },
  { label: "Create Trip", href: routes.createTrip, isActive: (p) => p === routes.createTrip },
  { label: "Browse Trips", href: routes.browseTrips, isActive: (p) => p === routes.browseTrips || p === "/trip-preview" },
  { label: "Play", href: routes.game, isActive: (p) => p === routes.game },
];

const LANDING_LINKS = [
  { label: "Browse trips", href: "#trips" },
  { label: "The planner", href: "#planner" },
  { label: "Group trips", href: "#groups" },
];

/** The landing page and the auth modal routes that render it. */
const LANDING_PATHS: string[] = [routes.landing, routes.login, routes.createAccount];

/** The app-wide navigation bar, mounted once in the root layout. */
export default function SiteHeader() {
  const pathname = usePathname();
  const { firebaseUser, loading, needsProfile } = useAuth();
  const { invites } = useInvites();
  // Remember which path the menu was opened on, so navigating closes it without an effect.
  const [menuPath, setMenuPath] = useState<string | null>(null);
  const menuOpen = menuPath === pathname;
  const menuId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const headerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      setMenuPath(null);
      buttonRef.current?.focus();
    }
    function onPointerDown(e: PointerEvent) {
      if (headerRef.current && !headerRef.current.contains(e.target as Node)) setMenuPath(null);
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [menuOpen]);

  const onLanding = LANDING_PATHS.includes(pathname);
  const signedIn = !loading && Boolean(firebaseUser);
  const signedOut = !loading && !firebaseUser;
  const showAppLinks = signedIn && !needsProfile;
  // Before Firebase has answered, both sets of buttons are in the page and <html data-auth> (set before first paint
  // from this browser's last sign-in, lib/authHint) shows the right one, so the bar is complete from the first frame
  // instead of filling in once auth and the profile load. Once Firebase answers, only the true set renders.
  const unknown = loading && !firebaseUser;
  // Firebase reported a user whose profile is still loading (a first sign-in on this browser): only the account
  // chip is certain, since the app links depend on whether they have a profile yet.
  const profilePending = loading && Boolean(firebaseUser);
  const inOnly = unknown ? " wp-auth-in" : "";
  const outOnly = unknown ? " wp-auth-out" : "";
  const renderAppLinks = showAppLinks || unknown;
  const renderSignedOut = signedOut || unknown;
  const renderAccount = signedIn || unknown || profilePending;
  const toggleMenu = () => setMenuPath(menuOpen ? null : pathname);

  // Pending invites for the My Trips badge: asked once per signed-in user, and again when one is answered (no polling).
  const uid = showAppLinks ? firebaseUser?.uid : undefined;
  useEffect(() => {
    if (uid) void refreshInvites();
    else if (!loading) clearInvites();
  }, [uid, loading]);
  const pendingCount = invites.length;

  // Pointing at My Trips starts loading the trip list, so it's on its way before the click lands.
  const warmTrips = showAppLinks && pathname !== routes.myTrips ? prefetchTripList : undefined;
  // And at Browse Trips, the tab it opens on (the traveler's suggestions when signed in, else the curated trips).
  const warmBrowse = showAppLinks && pathname !== routes.browseTrips
    ? () => warmBrowseTab(uid ?? null, uid ? "suggested" : "curated")
    : undefined;
  const warmFor = (href: string) =>
    href === routes.myTrips ? warmTrips : href === routes.browseTrips ? warmBrowse : undefined;
  const renderLink = (item: NavItem) => (
    <Link
      key={item.href}
      className="wp-nav-link"
      href={item.href}
      aria-current={item.isActive(pathname) ? "page" : undefined}
      {...(warmFor(item.href)
        ? { onMouseEnter: warmFor(item.href), onFocus: warmFor(item.href), onTouchStart: warmFor(item.href) }
        : {})}
    >
      {item.label}
      {item.href === routes.myTrips && pendingCount > 0 && (
        <span
          className="wp-tag wp-tag--solid"
          style={{ marginLeft: "var(--space-2)", padding: "0 var(--space-2)" }}
          aria-label={`${pendingCount} pending ${pendingCount === 1 ? "invite" : "invites"}`}
        >
          {pendingCount}
        </span>
      )}
    </Link>
  );

  return (
    <header className={onLanding ? "wp-navbar wp-navbar--landing" : "wp-navbar"} ref={headerRef}>
      <div className="w-full px-3 sm:px-6 lg:px-8 wp-navbar-inner">
        <Logo />

        {renderAppLinks && (
          <nav className={`wp-nav-links${inOnly}`} aria-label="Primary">
            {APP_LINKS.map(renderLink)}
          </nav>
        )}
        {renderSignedOut && onLanding && (
          <nav className={`wp-nav-links${outOnly}`} aria-label="Primary">
            {LANDING_LINKS.map((item) => (
              <a key={item.href} className="wp-nav-link" href={item.href}>{item.label}</a>
            ))}
          </nav>
        )}

        {renderSignedOut && (
          <div className={`wp-nav-actions${outOnly}`}>
            <Link className="wp-button wp-button--ghost" href={routes.login} scroll={false}>Log in</Link>
            <Link className="wp-button wp-button--primary" href={routes.createAccount} scroll={false}>Sign up</Link>
          </div>
        )}

        {renderAccount && (
          <div className={`${renderAppLinks ? "wp-nav-actions wp-nav-actions--desktop" : "wp-nav-actions"}${inOnly}`}>
            <AccountMenu />
          </div>
        )}
        {renderAppLinks && (
          <button
            ref={buttonRef}
            type="button"
            className={`wp-icon-button wp-nav-menu-button${inOnly}`}
            aria-label="Menu"
            aria-expanded={menuOpen}
            aria-controls={menuId}
            onClick={toggleMenu}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              {menuOpen ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
            </svg>
          </button>
        )}
      </div>

      {renderAppLinks && (
        <div id={menuId} className={`wp-nav-menu${inOnly}`} hidden={!menuOpen}>
          <nav aria-label="Mobile" style={{ display: "flex", flexDirection: "column" }}>
            {APP_LINKS.map(renderLink)}
          </nav>
          <div className="wp-nav-menu-account">
            <AccountMenu variant="inline" />
          </div>
        </div>
      )}
    </header>
  );
}
