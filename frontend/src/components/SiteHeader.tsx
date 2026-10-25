"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import UserMenu from "@/components/auth/UserMenu";
import Logo from "@/components/Logo";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

interface NavItem {
  label: string;
  href: string;
  /** True when the current path belongs to this item. */
  isActive: (pathname: string) => boolean;
}

const APP_LINKS: NavItem[] = [
  { label: "My Trips", href: routes.myTrips, isActive: (p) => p === routes.myTrips },
  { label: "Create Trip", href: routes.createTrip, isActive: (p) => p === routes.createTrip },
  { label: "Calendar", href: routes.calendar, isActive: (p) => p === routes.calendar },
  { label: "Settings", href: routes.preferences, isActive: (p) => p === routes.profile || p === "/settings" },
];

const LANDING_LINKS = [
  { label: "Browse trips", href: "#trips" },
  { label: "How it works", href: "#how" },
  { label: "Group trips", href: "#groups" },
];

/** The landing page and the auth modal routes that render it. */
const LANDING_PATHS: string[] = [routes.landing, routes.login, routes.createAccount];

/** Pages that still draw their own full-bleed header. Remove an entry once the page uses the app nav. */
const OWN_HEADER_PREFIXES = ["/weather", "/calendar", "/trip-planning"];

/** The app-wide navigation bar, mounted once in the root layout. */
export default function SiteHeader() {
  const pathname = usePathname();
  const { firebaseUser, loading, needsProfile } = useAuth();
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

  if (OWN_HEADER_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`))) return null;

  const onLanding = LANDING_PATHS.includes(pathname);
  // Auth-dependent parts stay out of the DOM until Firebase has answered, so the wrong buttons never flash.
  const signedIn = !loading && Boolean(firebaseUser);
  const signedOut = !loading && !firebaseUser;
  const showAppLinks = signedIn && !needsProfile;
  const toggleMenu = () => setMenuPath(menuOpen ? null : pathname);

  return (
    <header className="wp-navbar" ref={headerRef}>
      <div className="wp-container wp-navbar-inner">
        <Logo />

        {showAppLinks && (
          <nav className="wp-nav-links" aria-label="Primary">
            {APP_LINKS.map((item) => (
              <Link key={item.href} className="wp-nav-link" href={item.href} aria-current={item.isActive(pathname) ? "page" : undefined}>
                {item.label}
              </Link>
            ))}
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
            <Link className="wp-button wp-button--primary wp-button--sm" href={routes.createAccount} scroll={false}>Sign up</Link>
          </div>
        )}

        {signedIn && (
          <div className={showAppLinks ? "wp-nav-actions wp-nav-actions--desktop" : "wp-nav-actions"}>
            <UserMenu showMyTrips={false} usernameClassName="wp-body-sm" buttonClassName="wp-button wp-button--secondary wp-button--sm" />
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
            {APP_LINKS.map((item) => (
              <Link key={item.href} className="wp-nav-link" href={item.href} aria-current={item.isActive(pathname) ? "page" : undefined}>
                {item.label}
              </Link>
            ))}
          </nav>
          <div className="wp-nav-menu-account">
            <UserMenu showMyTrips={false} usernameClassName="wp-body-sm" buttonClassName="wp-button wp-button--secondary wp-button--sm" />
          </div>
        </div>
      )}
    </header>
  );
}
