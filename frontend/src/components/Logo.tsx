import Link from "next/link";
import { routes } from "@/lib/routes";

export default function Logo() {
  return (
    <Link className="wp-logo" href={routes.landing}>
      <span className="wp-logo-mark">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" />
          <circle cx="12" cy="9.5" r="2.5" />
        </svg>
      </span>
      Waypoint
    </Link>
  );
}
