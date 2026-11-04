/**
 * A choice that can be included, excluded or left off (trip styles, kinds of places to stay): the two lists it lives
 * in, kept apart, so nothing is ever both.
 */
export type IncludeExcludeState = "include" | "exclude" | "off";

export interface IncludeExcludeLists {
  included: string[];
  excluded: string[];
}

export function stateOf(value: string, lists: IncludeExcludeLists): IncludeExcludeState {
  if (lists.included.includes(value)) return "include";
  if (lists.excluded.includes(value)) return "exclude";
  return "off";
}

/** Include, then exclude, then off again: what clicking the card does. */
export function cycleState(value: string, lists: IncludeExcludeLists): IncludeExcludeLists {
  const next: Record<IncludeExcludeState, IncludeExcludeState> = { off: "include", include: "exclude", exclude: "off" };
  return setState(value, next[stateOf(value, lists)], lists);
}

/** The ✓ or ✕ button: on, or back off if it already was. */
export function toggleState(value: string, to: "include" | "exclude", lists: IncludeExcludeLists): IncludeExcludeLists {
  return setState(value, stateOf(value, lists) === to ? "off" : to, lists);
}

export function setState(value: string, to: IncludeExcludeState, lists: IncludeExcludeLists): IncludeExcludeLists {
  const included = lists.included.filter((v) => v !== value);
  const excluded = lists.excluded.filter((v) => v !== value);
  if (to === "include") included.push(value);
  if (to === "exclude") excluded.push(value);
  return { included, excluded };
}
