// A one-time message to show on the next page, e.g. "You were removed from this trip." on My Trips. Kept in
// sessionStorage so it survives the navigation but not a later visit.

const KEY = "waypoint_flash_message";

export function setFlashMessage(message: string): void {
  try {
    sessionStorage.setItem(KEY, message);
  } catch {
    // storage blocked: the message is only a nicety
  }
}

/** The pending message, if any, and forget it. */
export function takeFlashMessage(): string | null {
  try {
    const message = sessionStorage.getItem(KEY);
    if (message) sessionStorage.removeItem(KEY);
    return message;
  } catch {
    return null;
  }
}
