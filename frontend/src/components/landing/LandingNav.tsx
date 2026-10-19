"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import UserMenu from "@/components/auth/UserMenu";
import Logo from "@/components/Logo";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

const LINKS = [
  { href: "#trips", label: "Browse trips" },
  { href: "#how", label: "How it works" },
  { href: "#groups", label: "Group trips" },
];

/** Where the nav samples the page to decide light or dark: its own vertical middle. */
const PROBE_Y = 36;

/** Fixed, transparent landing nav. Turns cream over `[data-nav-dark]` sections; a full-screen menu below 768px. */
export default function LandingNav() {
  const { firebaseUser, loading } = useAuth();
  const [tone, setTone] = useState<"light" | "dark">("light");
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const onDark = Array.from(document.querySelectorAll<HTMLElement>("[data-nav-dark]")).some((el) => {
        const r = el.getBoundingClientRect();
        return r.top <= PROBE_Y && r.bottom > PROBE_Y;
      });
      setTone(onDark ? "dark" : "light");
      setScrolled(window.scrollY > 8);
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(update);
    };
    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.cancelAnimationFrame(frame);
    };
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    toggleRef.current?.focus();
  }, []);

  // While the menu is open: lock page scroll, close on Escape or on widening past mobile, keep Tab inside the nav.
  useEffect(() => {
    if (!open) return;
    const header = headerRef.current;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    header?.querySelector<HTMLElement>(".lp-menu a, .lp-menu button")?.focus();

    const wide = window.matchMedia("(min-width: 48rem)");
    const onWide = () => wide.matches && setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return close();
      if (e.key !== "Tab" || !header) return;
      const items = Array.from(
        header.querySelectorAll<HTMLElement>(".lp-nav-bar .wp-logo, .lp-nav-toggle, .lp-menu a, .lp-menu button"),
      );
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    wide.addEventListener("change", onWide);
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      wide.removeEventListener("change", onWide);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, close]);

  const authActions = loading ? null : firebaseUser ? (
    <UserMenu usernameClassName="wp-body-sm lp-nav-user" buttonClassName="wp-button wp-button--ghost" />
  ) : (
    <>
      <Link className="wp-button wp-button--ghost" href={routes.login} scroll={false}>Log in</Link>
      <Link className="wp-button wp-button--primary wp-button--sm" href={routes.createAccount} scroll={false}>Create account</Link>
    </>
  );

  return (
    <header
      ref={headerRef}
      className="lp-nav"
      data-tone={open ? "light" : tone}
      data-scrolled={scrolled && !open}
      data-open={open}
    >
      <div className="lp-nav-bar">
        <Logo />
        <nav className="lp-nav-links" aria-label="Primary">
          {LINKS.map((l) => (
            <a key={l.href} className="lp-nav-link" href={l.href}>{l.label}</a>
          ))}
        </nav>
        <div className="lp-nav-actions">{authActions}</div>
        <button
          ref={toggleRef}
          type="button"
          className="lp-nav-toggle"
          aria-expanded={open}
          aria-controls="lp-menu"
          aria-label={open ? "Close menu" : "Open menu"}
          onClick={() => (open ? close() : setOpen(true))}
        >
          {open ? (
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M18 6 6 18M6 6l12 12" />
            </svg>
          ) : (
            <span className="lp-nav-lines" aria-hidden="true">
              <span className="lp-nav-line lp-nav-line--top" />
              <span className="lp-nav-line" />
            </span>
          )}
        </button>
      </div>

      <div id="lp-menu" className="lp-menu" hidden={!open}>
        <nav className="lp-menu-links" aria-label="Menu">
          {LINKS.map((l) => (
            <a key={l.href} className="lp-menu-link" href={l.href} onClick={() => setOpen(false)}>{l.label}</a>
          ))}
        </nav>
        <div className="lp-menu-actions" onClick={(e) => (e.target as HTMLElement).closest("a") && setOpen(false)}>
          {authActions}
        </div>
      </div>
    </header>
  );
}
