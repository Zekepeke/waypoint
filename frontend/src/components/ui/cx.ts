/** Joins class names, dropping falsy entries and duplicates. */
export function cx(...parts: Array<string | false | null | undefined>): string {
  const seen = new Set<string>();
  for (const part of parts) {
    if (part) for (const name of part.split(/\s+/)) if (name) seen.add(name);
  }
  return [...seen].join(" ");
}
