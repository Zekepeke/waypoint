import Link from "next/link";
import { routes } from "@/lib/routes";

export default function ClosingCta() {
  return (
    <section className="lp-cta" data-nav-dark aria-labelledby="lp-cta-title">
      <div className="wp-container lp-cta-inner">
        <h2 className="lp-cta-title" id="lp-cta-title">
          Close the tabs.
          <br />
          <span className="lp-emphasis-inverse">Open the road.</span>
        </h2>
        <div className="lp-cta-side">
          <p className="wp-body-lg lp-cta-sub">Free to browse. Make an account when you want to save, edit, and share a plan.</p>
          <div className="lp-cta-actions">
            <Link className="wp-button wp-button--primary wp-button--lg" href={routes.createAccount} scroll={false}>Create account</Link>
            <Link className="wp-button wp-button--secondary wp-button--lg" href={routes.login} scroll={false}>Log in</Link>
          </div>
        </div>
      </div>
    </section>
  );
}
