"use client";

import Link from "next/link";

import UserMenu from "@/components/auth/UserMenu";
import Logo from "@/components/Logo";
import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

export default function SiteHeader() {
  const { firebaseUser, loading } = useAuth();

  return (
    <header className="wp-navbar">
      <div className="wp-container wp-navbar-inner">
        <Logo />
        <nav className="site-nav" aria-label="Primary">
          <a className="site-nav-link" href="#trips">Browse trips</a>
          <a className="site-nav-link" href="#how">How it works</a>
          <a className="site-nav-link" href="#groups">Group trips</a>
        </nav>
        <div className="site-nav-actions">
          {loading ? null : firebaseUser ? (
            <UserMenu usernameClassName="wp-body-sm" buttonClassName="wp-button wp-button--ghost" />
          ) : (
            <>
              <Link className="wp-button wp-button--ghost" href={routes.login} scroll={false}>Log in</Link>
              <Link className="wp-button wp-button--primary wp-button--sm" href={routes.createAccount} scroll={false}>Create account</Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
