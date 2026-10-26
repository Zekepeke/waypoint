import Link from "next/link";
import { routes } from "@/lib/routes";

/** The last scene: night falls over the ridges and the page ends where the trip does. */
export default function ClosingCta() {
  return (
    <section className="lp-cta" id="lp-cta" aria-labelledby="lp-cta-title">
      <div className="wp-container lp-cta-inner">
        <h2 className="lp-cta-title" id="lp-cta-title">
          Close the tabs.
          <br />
          <span className="wp-emphasis">Open the road.</span>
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
