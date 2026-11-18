/**
 * Which of Trip Wrapped's middle slides to show: the most interesting of those the trip has real data for, at most
 * MAX_MIDDLE_SLIDES, and no more than MAX_PER_TOPIC on any one topic (photos, reviews, the group, ...) unless there's
 * nothing else left to show. The intro and the finale always show, around these.
 */

export const MAX_MIDDLE_SLIDES = 8;
export const MAX_PER_TOPIC = 3;

export interface SlideChoice {
  id: string;
  /** How interesting it is for this trip, higher first. */
  score: number;
  /** What it's about; a slide counts against every topic it has (a group photo slide: "photos" and "group"). */
  topics: string[];
}

/**
 * The slides to show, in the order given (the story's order), chosen by score. First, the best scoring that keep each
 * topic to MAX_PER_TOPIC; then, while there's room, the best of the rest even past that (every other slide having
 * been used or left out for want of data). Fewer than MAX_MIDDLE_SLIDES when there aren't enough.
 */
export function selectSlides<T extends SlideChoice>(
  candidates: T[],
  max: number = MAX_MIDDLE_SLIDES,
  perTopic: number = MAX_PER_TOPIC,
): T[] {
  const ranked = candidates
    .map((c, order) => ({ c, order }))
    .sort((a, b) => b.c.score - a.c.score || a.order - b.order);
  const chosen = new Set<number>();
  const perTopicCount = new Map<string, number>();
  const fits = (c: T) => c.topics.every((t) => (perTopicCount.get(t) ?? 0) < perTopic);
  const take = (order: number, c: T) => {
    chosen.add(order);
    for (const t of c.topics) perTopicCount.set(t, (perTopicCount.get(t) ?? 0) + 1);
  };

  for (const { c, order } of ranked) {
    if (chosen.size >= max) break;
    if (fits(c)) take(order, c);
  }
  for (const { c, order } of ranked) {
    if (chosen.size >= max) break;
    if (!chosen.has(order)) take(order, c);
  }
  return candidates.filter((_, order) => chosen.has(order));
}
