/** Mirrors the backend rule in app/schemas/users.py (USERNAME_PATTERN). */
export const USERNAME_PATTERN = /^[a-z0-9][a-z0-9_]{2,19}$/;

export const USERNAME_HELP =
  "3-20 characters: lowercase letters, numbers, and underscores, starting with a letter or number.";

export function normalizeUsername(raw: string): string {
  return raw.trim().toLowerCase();
}
