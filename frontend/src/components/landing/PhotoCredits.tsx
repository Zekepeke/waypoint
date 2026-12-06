import { ALL_PHOTOS } from "@/components/landing/plannerDemo";
import { premadeContent } from "@/lib/premadeTrips";
import { tripPhotos } from "@/lib/tripPhotos";

// Every photo the landing page shows: the premade trips' and the planner demo's.
const credits = [...premadeContent.map((c) => tripPhotos[c.slug]).filter((p) => p !== undefined), ...ALL_PHOTOS];

function CreditText() {
  return (
    <>
      Photos from Wikimedia Commons:{" "}
      {credits.map((p, i) => (
        <span key={p.src}>
          <a href={p.source} target="_blank" rel="noopener noreferrer">
            {p.credit}
          </a>{" "}
          ({p.license}){i < credits.length - 1 ? ", " : ". "}
        </span>
      ))}
      Times, hours and forecasts in the planner above are sample values.
    </>
  );
}

/**
 * The landing page's photo credits (their licenses ask for them), at the very bottom, under the footer. On wider
 * screens they're a line of small print; on phones, where that line would fill the screen, they fold behind a
 * "Photo credits" disclosure (landing.css shows one or the other, so the links are on the page either way).
 */
export default function PhotoCredits() {
  return (
    <div className="lp-credits-bar">
      <p className="wp-container wp-caption lp-credits lp-credits--wide">
        <CreditText />
      </p>
      <details className="wp-container lp-credits-fold">
        <summary className="wp-caption lp-credits-summary">Photo credits</summary>
        <p className="wp-caption lp-credits">
          <CreditText />
        </p>
      </details>
    </div>
  );
}
