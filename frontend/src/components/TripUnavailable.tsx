import { Button } from "@/components/ui";
import { routes } from "@/lib/routes";

/**
 * Why a trip can't be shown:
 * - "private": it exists but its owner hasn't made it public (the API answered 403)
 * - "missing": there is no such trip (404)
 * - "load-failed": the trip couldn't be fetched (network, server); it may be perfectly fine
 */
export type TripUnavailableReason = "private" | "missing" | "load-failed";

interface TripUnavailableProps {
  reason: TripUnavailableReason;
  signedIn: boolean;
  /** Where "Log in" goes: the login page, coming back to this trip afterwards. */
  loginHref: string;
  onRetry: () => void;
  /** Signed-in visitors' way out (My Trips). */
  onBack: () => void;
}

/** The full-page state for a trip that can't be shown, worded for who is looking and why. */
export default function TripUnavailable({ reason, signedIn, loginHref, onRetry, onBack }: TripUnavailableProps) {
  let title: string;
  let body: string;
  let actions: React.ReactNode;

  if (reason === "load-failed") {
    title = "We couldn't load this trip";
    body = "Check your connection and try again.";
    actions = (
      <>
        <Button onClick={onRetry}>Try again</Button>
        {signedIn ? (
          <Button variant="secondary" onClick={onBack}>Back to My Trips</Button>
        ) : (
          <Button variant="secondary" href={routes.landing}>Back to home</Button>
        )}
      </>
    );
  } else if (signedIn) {
    // Signed in: they are not on the trip, or it is gone.
    title = "You don't have access to this trip";
    body = "It may have been deleted, or you may no longer be on it. Ask the owner to invite you again.";
    actions = <Button onClick={onBack}>Back to My Trips</Button>;
  } else if (reason === "private") {
    title = "This trip is private";
    body = "Its owner hasn't made it public. If it was shared with you, log in to see it.";
    actions = (
      <>
        <Button href={loginHref}>Log in</Button>
        <Button variant="secondary" href={routes.browseTrips}>Browse trips</Button>
      </>
    );
  } else {
    title = "We can't find this trip";
    body = "It may have been removed, or the link may be wrong.";
    actions = (
      <>
        <Button href={routes.browseTrips}>Browse trips</Button>
        <Button variant="secondary" href={routes.landing}>Back to home</Button>
      </>
    );
  }

  return (
    <div className="wp-state" role="alert" style={{ maxWidth: "26rem" }}>
      <h1 className="wp-h3" style={{ marginBottom: "var(--space-2)" }}>
        {title}
      </h1>
      <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)", marginBottom: "var(--space-5)" }}>
        {body}
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "var(--space-3)" }}>{actions}</div>
    </div>
  );
}
