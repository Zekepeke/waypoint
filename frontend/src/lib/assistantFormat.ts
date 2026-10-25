/** Pure helpers for the trip assistant's stream and answers (no imports, so they can be tested on their own). */

/** The traveler's wall-clock time with its UTC offset ("2026-11-07T18:30:00-05:00"), so "tonight" means theirs. */
export function localNowIso(now: Date = new Date()): string {
  const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, "0");
  const offset = -now.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return (
    `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}` +
    `T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}` +
    `${sign}${pad(offset / 60)}:${pad(offset % 60)}`
  );
}

export type Frame = { event: string; data: string };

/** Complete frames ("event: x\ndata: {...}\n\n") in `buffer`, and what's left over. */
export function parseFrames(buffer: string): { frames: Frame[]; rest: string } {
  const frames: Frame[] = [];
  const parts = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = parts.pop() ?? "";
  for (const part of parts) {
    let event = "message";
    const data: string[] = [];
    for (const line of part.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length > 0) frames.push({ event, data: data.join("\n") });
  }
  return { frames, rest };
}

export type AnswerPart = { kind: "text"; text: string } | { kind: "place"; placeId: string; name: string };

/** An answer split into text and place links ([[place:PLACE_ID|Name]]). */
export function splitPlaceLinks(text: string): AnswerPart[] {
  const parts: AnswerPart[] = [];
  const pattern = /\[\[place:([^|\]\s]+)\|([^\]]+)\]\]/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const at = match.index ?? 0;
    if (at > last) parts.push({ kind: "text", text: text.slice(last, at) });
    parts.push({ kind: "place", placeId: match[1], name: match[2] });
    last = at + match[0].length;
  }
  if (last < text.length) parts.push({ kind: "text", text: text.slice(last) });
  return parts;
}
