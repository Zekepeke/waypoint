import Link from "next/link";
import { routes } from "@/lib/routes";

export default function ClosingCta() {
  return (
    <section className="lp-band">
      <div className="wp-container lp-cta">
        <h2 className="wp-h1">
          Close the tabs. <span className="wp-emphasis">Open the road.</span>
        </h2>
        <div className="lp-cta-actions">
          <Link className="wp-button wp-button--primary wp-button--lg" href={routes.createAccount} scroll={false}>Create account</Link>
          <Link className="wp-button wp-button--secondary wp-button--lg" href={routes.login} scroll={false}>Log in</Link>
        </div>
      </div>
    </section>
  );
}
