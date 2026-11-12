"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import AccountMenu from "@/components/auth/AccountMenu";
import Logo from "@/components/Logo";
import { useAuth } from "@/context/AuthContext";
import { clearInvites, refreshInvites, useInvites } from "@/lib/invites";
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
  { label: "My Trips", href: routes.myTrips, isActive: (p) => p === routes.myTrips },
  { label: "Create Trip", href: routes.createTrip, isActive: (p) => p === routes.createTrip },
  { label: "Browse Trips", href: routes.browseTrips, isActive: (p) => p === routes.browseTrips || p === "/trip-preview" },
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
  // Auth-dependent parts stay out of the DOM until Firebase has answered, so the wrong buttons never flash.
  const signedIn = !loading && Boolean(firebaseUser);
  const signedOut = !loading && !firebaseUser;
  const showAppLinks = signedIn && !needsProfile;
  const toggleMenu = () => setMenuPath(menuOpen ? null : pathname);

  // Pending invites for the My Trips badge: asked once per signed-in user, and again when one is answered (no polling).
  const uid = showAppLinks ? firebaseUser?.uid : undefined;
  useEffect(() => {
    if (uid) void refreshInvites();
    else if (!loading) clearInvites();
  }, [uid, loading]);
  const pendingCount = invites.length;

  const renderLink = (item: NavItem) => (
    <Link key={item.href} className="wp-nav-link" href={item.href} aria-current={item.isActive(pathname) ? "page" : undefined}>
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

        {showAppLinks && (
          <nav className="wp-nav-links" aria-label="Primary">
            {APP_LINKS.map(renderLink)}
          </nav>
        )}
        {signedOut && onLanding && (
          <nav className="wp-nav-links" aria-label="Primary">
            {LANDING_LINKS.map((item) => (
              <a key={item.href} className="wp-nav-link" href={item.href}>{item.label}</a>
            ))}
          </nav>
        )}

        {signedOut && (
          <div className="wp-nav-actions">
            <Link className="wp-button wp-button--ghost" href={routes.login} scroll={false}>Log in</Link>
            <Link className="wp-button wp-button--primary" href={routes.createAccount} scroll={false}>Sign up</Link>
          </div>
        )}

        {signedIn && (
          <div className={showAppLinks ? "wp-nav-actions wp-nav-actions--desktop" : "wp-nav-actions"}>
            <AccountMenu />
          </div>
        )}
        {showAppLinks && (
          <button
            ref={buttonRef}
            type="button"
            className="wp-icon-button wp-nav-menu-button"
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

      {showAppLinks && (
        <div id={menuId} className="wp-nav-menu" hidden={!menuOpen}>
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
