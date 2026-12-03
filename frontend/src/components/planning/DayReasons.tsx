import type { PlanDayReason } from "@/lib/api";
import { reasonTexts } from "@/lib/dayReasons";

/** Why the planner planned the day this way (rain, sunset, typical weather), under the day's weather. Nothing for a
 * day without reasons, so older plans look as they always did. */
export default function DayReasons({ reasons, planDate }: { reasons?: PlanDayReason[] | null; planDate?: string | null }) {
  const texts = reasonTexts(reasons, planDate);
  if (texts.length === 0) return null;
  return (
    <ul className="wp-caption text-muted space-y-0.5 min-w-0" aria-label="Why this day is planned this way">
      {texts.map((text) => (
        <li key={text} className="break-words">
          {text}
        </li>
      ))}
    </ul>
  );
}
