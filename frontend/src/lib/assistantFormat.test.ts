import { describe, expect, it } from "vitest";

import { localNowIso, parseFrames, splitBold, splitPlaceLinks } from "@/lib/assistantFormat";

describe("parseFrames", () => {
  it("returns complete frames and keeps a partial one for the next chunk", () => {
    const { frames, rest } = parseFrames('event: delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"mess');
    expect(frames).toEqual([{ event: "delta", data: '{"text":"Hi"}' }]);
    expect(rest).toBe('event: done\ndata: {"mess');
  });

  it("reassembles a stream however it was chunked", () => {
    const body = 'event: tool_start\ndata: {"callId":"c1"}\n\nevent: delta\ndata: {"text":"Musée"}\n\n';
    let buffer = "";
    const events: string[] = [];
    for (let i = 0; i < body.length; i += 3) {
      buffer += body.slice(i, i + 3);
      const { frames, rest } = parseFrames(buffer);
      buffer = rest;
      events.push(...frames.map((f) => `${f.event}:${f.data}`));
    }
    expect(events).toEqual(['tool_start:{"callId":"c1"}', 'delta:{"text":"Musée"}']);
  });
});

describe("answer text", () => {
  it("splits place links out of an answer", () => {
    expect(splitPlaceLinks("First is [[place:p_rodin|Musée Rodin]] at 10:00.")).toEqual([
      { kind: "text", text: "First is " },
      { kind: "place", placeId: "p_rodin", name: "Musée Rodin" },
      { kind: "text", text: " at 10:00." },
    ]);
  });

  it("marks **bold** runs", () => {
    expect(splitBold("the **Louvre** at 9")).toEqual([
      { text: "the ", bold: false },
      { text: "Louvre", bold: true },
      { text: " at 9", bold: false },
    ]);
  });
});

describe("localNowIso", () => {
  it("is the wall-clock time with its UTC offset", () => {
    expect(localNowIso(new Date(2026, 10, 7, 18, 30, 5))).toMatch(/^2026-11-07T18:30:05[+-]\d{2}:\d{2}$/);
  });
});
