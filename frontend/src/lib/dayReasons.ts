import type { PlanDayReason } from "@/lib/api";

/** "16:31" as "4:31 PM" (the place's local time, as the plan gives it). */
export function clock12(hhmm: unknown): string | null {
  if (typeof hhmm !== "string") return null;
  const match = /^(\d{1,2}):(\d{2})/.exec(hhmm);
  if (!match) return null;
  const hours = Number(match[1]);
  const suffix = hours >= 12 ? "PM" : "AM";
  const twelve = hours % 12 === 0 ? 12 : hours % 12;
  return match[2] === "00" ? `${twelve} ${suffix}` : `${twelve}:${match[2]} ${suffix}`;
}

/** "2026-12-06" as "Sun, Dec 6" (a calendar date: no time zone may move it). */
export function shortDate(iso: unknown): string | null {
  if (typeof iso !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

/**
 * One short sentence for why a day is planned the way it is, or null for a reason it can't word (an unknown code,
 * or one missing what it needs). `planDate` is the day's own date: a traded rainy day reads differently on the rainy
 * date and on the drier one that took its outdoor day.
 */
export function reasonText(reason: PlanDayReason, planDate?: string | null): string | null {
  const p = reason.params ?? {};
  switch (reason.code) {
    case "rain_moved": {
      const day = planDate?.slice(0, 10);
      if (day && day === p.from) {
        const to = shortDate(p.to);
        return to ? `Outdoor day moved to ${to}, a drier date.` : "Outdoor day moved to a drier date.";
      }
      const from = shortDate(p.from);
      return from ? `Outdoor day moved here from ${from}, when rain is likely.` : "Outdoor day moved here from a rainy date.";
    }
    case "rain_indoor_hours": {
      const from = clock12(p.from);
      const to = clock12(p.to);
      return from && to ? `Outdoor stops kept out of the rain from ${from} to ${to}.` : "Outdoor stops kept out of the rain.";
    }
    case "must_visit_in_rain":
      return typeof p.place === "string" ? `${p.place} stays in the plan even though rain is likely.` : null;
    case "sunset": {
      const time = clock12(p.time);
      return time ? `Outdoor stops end before sunset at ${time}.` : null;
    }
    case "typical_weather":
      return "Planned with typical weather for this time of year.";
    case "regenerated": {
      const relaxed = p.pace === "relaxed";
      const indoor = p.indoor_only === true;
      if (relaxed && indoor) return "Day rebuilt at a relaxed pace, indoors only.";
      if (relaxed) return "Day rebuilt at a relaxed pace.";
      if (indoor) return "Day rebuilt with indoor stops only.";
      return "Day rebuilt around your settings.";
    }
    default:
      return null;
  }
}

/** The day's reasons as sentences, in the planner's order, each said once. */
export function reasonTexts(reasons: PlanDayReason[] | null | undefined, planDate?: string | null): string[] {
  const texts = (reasons ?? []).map((r) => reasonText(r, planDate)).filter((t): t is string => Boolean(t));
  return Array.from(new Set(texts));
}
