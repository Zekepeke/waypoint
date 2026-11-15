// Kept apart from lib/authHint (which uses React hooks) so the root layout, a server component, can import it.

/** Where this browser keeps the last signed-in user's profile (see lib/authHint). */
export const AUTH_HINT_KEY = "waypoint-auth";

/**
 * Runs before first paint: marks <html data-auth="in"> when a signed-in user's profile is saved, so the nav's
 * signed-in buttons show at once (see the data-auth rule in styles/theme.css).
 */
export const AUTH_HINT_SCRIPT = `try{if(localStorage.getItem("${AUTH_HINT_KEY}"))document.documentElement.dataset.auth="in"}catch(e){}`;
