import { iconPaths } from "@/lib/icons";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlanActivity, PlanDay } from "@/lib/api";
import { buildTripIcs, buildTripPdfHtml, exportTrip, printTripPdf, type TripExportData } from "@/lib/tripExport";

function activity(overrides: Partial<PlanActivity> = {}): PlanActivity {
  return { name: "Sagrada Família", category: "landmark", startTime: "09:00", endTime: "11:00", ...overrides };
}

function day(date: string, activities: PlanActivity[], overrides: Partial<PlanDay> = {}): PlanDay {
  return { date, dayIndex: 0, kind: "city", stopName: "Barcelona", activities, ...overrides };
}

function trip(days: PlanDay[], overrides: Partial<TripExportData> = {}): TripExportData {
  return {
    tripId: "trip-1",
    name: "Barcelona Weekend",
    startDate: "2026-06-15",
    endDate: "2026-06-16",
    destination: "Barcelona, Spain",
    days,
    ...overrides,
  };
}

const NOW = new Date("2026-05-01T12:34:56.789Z");

/** The file's logical lines, with folded continuation lines joined back up (RFC 5545 3.1). */
const unfold = (ics: string) => ics.replace(/\r\n /g, "").split("\r\n");
/** Each VEVENT's lines, keyed by property name. */
function events(ics: string): Record<string, string>[] {
  const out: Record<string, string>[] = [];
  let current: Record<string, string> | null = null;
  for (const line of unfold(ics)) {
    if (line === "BEGIN:VEVENT") current = {};
    else if (line === "END:VEVENT" && current) {
      out.push(current);
      current = null;
    } else if (current) {
      const colon = line.indexOf(":");
      current[line.slice(0, colon)] = line.slice(colon + 1);
    }
  }
  return out;
}

describe("buildTripIcs", () => {
  it("writes a calendar with one event per scheduled activity, in floating local time", () => {
    const ics = buildTripIcs(
      trip([
        day("2026-06-15", [
          activity({ address: "Carrer de Mallorca 401", location: { lat: 41.4036, lng: 2.1744 }, website: "https://sagradafamilia.org" }),
          activity({ name: "El Xampanyet", category: "restaurant", isMeal: true, startTime: "13:00", endTime: "14:15" }),
        ]),
        day("2026-06-16", [activity({ name: "Park Güell", startTime: "10:30", endTime: "12:00" })]),
      ]),
      NOW,
    );

    const lines = unfold(ics);
    expect(lines.slice(0, 6)).toEqual([
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//Waypoint//Trip Export//EN",
      "CALSCALE:GREGORIAN",
      "METHOD:PUBLISH",
      "X-WR-CALNAME:Barcelona Weekend",
    ]);
    expect(lines.at(-2)).toBe("END:VCALENDAR");
    expect(ics.endsWith("\r\n")).toBe(true);
    expect(ics.replace(/\r\n/g, "")).not.toMatch(/\n/); // every line ends in CRLF

    const [sagrada, lunch, park] = events(ics);
    expect(sagrada).toMatchObject({
      UID: "trip-1-2026-06-15-0@waypoint",
      DTSTAMP: "20260501T123456Z",
      DTSTART: "20260615T090000",
      DTEND: "20260615T110000",
      SUMMARY: "Sagrada Família",
      LOCATION: "Sagrada Família\\, Carrer de Mallorca 401",
      CATEGORIES: "landmark",
      GEO: "41.4036;2.1744",
      URL: "https://sagradafamilia.org",
    });
    expect(lunch).toMatchObject({ UID: "trip-1-2026-06-15-1@waypoint", DTSTART: "20260615T130000", DTEND: "20260615T141500", CATEGORIES: "Meal" });
    expect(lunch).not.toHaveProperty("GEO");
    expect(lunch).not.toHaveProperty("URL");
    expect(park).toMatchObject({ UID: "trip-1-2026-06-16-0@waypoint", DTSTART: "20260616T103000", DTEND: "20260616T120000", LOCATION: "Park Güell" });
  });

  it("escapes commas, semicolons, backslashes and newlines in text", () => {
    const ics = buildTripIcs(
      trip([day("2026-06-15", [activity({ name: "Bar; Café, \\Tapas\\", summary: "Tapas bar\nsince 1929", category: "" })])], {
        name: "Spain, Portugal; 2026",
      }),
      NOW,
    );
    const [event] = events(ics);
    expect(unfold(ics)).toContain("X-WR-CALNAME:Spain\\, Portugal\\; 2026");
    expect(event.SUMMARY).toBe("Bar\\; Café\\, \\\\Tapas\\\\");
    expect(event.DESCRIPTION).toBe("Tapas bar\\nsince 1929\\nPlanned with Waypoint");
    expect(event.CATEGORIES).toBe("Activity"); // no category to show
  });

  it("puts the summary (or category), cost, hours, phone and website in the description", () => {
    const [full, bare] = events(
      buildTripIcs(
        trip([
          day("2026-06-15", [
            activity({
              summary: "Gaudí's basilica",
              estimatedCostUsd: 33,
              openingHours: "Mo-Su 09:00-18:00",
              phone: "+34 932 08 04 14",
              website: "https://sagradafamilia.org",
            }),
            activity({ name: "Beach", category: "beach", startTime: "15:00", endTime: "17:00" }),
          ]),
        ]),
        NOW,
      ),
    );
    expect(full.DESCRIPTION).toBe(
      "Gaudí's basilica\\nEstimated cost: $33\\nHours: Mo-Su 09:00-18:00\\nPhone: +34 932 08 04 14\\nhttps://sagradafamilia.org\\nPlanned with Waypoint",
    );
    expect(bare.DESCRIPTION).toBe("beach\\nPlanned with Waypoint");
  });

  it("runs events past midnight into the next day, and gives an event with no end an hour", () => {
    const [lateDinner, overnight, noEnd] = events(
      buildTripIcs(
        trip([
          day("2026-06-30", [
            activity({ name: "Late dinner", startTime: "23:00", endTime: "00:30" }),
            activity({ name: "Night tour", startTime: "24:15", endTime: "25:45" }), // the plan writes hours past 24
            activity({ name: "Sunset", startTime: "20:30", endTime: "" }),
          ]),
        ]),
        NOW,
      ),
    );
    expect(lateDinner).toMatchObject({ DTSTART: "20260630T230000", DTEND: "20260701T003000" });
    expect(overnight).toMatchObject({ DTSTART: "20260701T001500", DTEND: "20260701T014500" });
    expect(noEnd).toMatchObject({ DTSTART: "20260630T203000", DTEND: "20260630T213000" });
  });

  it("leaves out activities without a start time, keeping the others' UIDs stable", () => {
    const evs = events(
      buildTripIcs(trip([day("2026-06-15", [activity({ name: "Somewhere", startTime: "" }), activity({ name: "Museum" })])]), NOW),
    );
    expect(evs.map((e) => e.SUMMARY)).toEqual(["Museum"]);
    expect(evs[0].UID).toBe("trip-1-2026-06-15-1@waypoint");
  });

  it("folds lines longer than 75 bytes, without splitting a multi-byte character", () => {
    const name = "Basílica de la Sagrada Família — Temple Expiatori de la Sagrada Família, Barcelona ".repeat(3);
    const ics = buildTripIcs(trip([day("2026-06-15", [activity({ name })])]), NOW);

    const encoder = new TextEncoder();
    const physical = ics.split("\r\n").slice(0, -1);
    for (const line of physical) {
      expect(encoder.encode(line).length).toBeLessThanOrEqual(75);
      expect(line).not.toContain("�");
    }
    expect(physical.some((line) => line.startsWith(" "))).toBe(true);
    expect(events(ics)[0].SUMMARY).toBe(name.replace(/,/g, "\\,"));
  });
});

describe("buildTripPdfHtml", () => {
  const plan = [
    day(
      "2026-06-15",
      [
        // Out of order: the PDF sorts by start time.
        activity({ name: "Park Güell", startTime: "15:00", endTime: "17:00", travelMinutesFromPrevious: 25, location: { lat: 41.4145, lng: 2.1527 } }),
        activity({ name: "Café Central", category: "cafe", isMeal: true, startTime: "08:00", endTime: "08:45", rating: 4.56 }),
        activity({
          name: "Sagrada Família",
          startTime: "09:00",
          endTime: "11:00",
          travelMinutesFromPrevious: 10,
          mustVisit: true,
          address: "Carrer de Mallorca 401",
          estimatedCostUsd: 33,
          location: { lat: 41.4036, lng: 2.1744 },
        }),
      ],
      { weather: { maxTemperature: 86, minTemperature: 68, condition: "Partly cloudy", precipitationLikelihood: 20, sunrise: "2026-06-15T06:20" } },
    ),
    day("2026-06-16", []), // nothing planned: left out
    day("2026-06-17", [activity({ name: "Beach", category: "beach", estimatedCostUsd: 0 })], { stopName: "" }),
  ];

  it("shows the trip overview: days, totals, budget, pace and estimated cost", () => {
    const html = buildTripPdfHtml(trip(plan, { budgetUsd: 1500, pace: "relaxed", estimatedCostUsd: 820 }));
    expect(html).toContain("Trip Itinerary · 2 Days");
    expect(html).toContain("<h1>Barcelona Weekend</h1>");
    expect(html).toContain("Mon, Jun 15 – Tue, Jun 16, 2026 · Barcelona, Spain");
    expect(html).toMatch(/<div class="num">3<\/div><div class="lbl">Activities/);
    expect(html).toMatch(/<div class="num">1<\/div><div class="lbl">Meal Breaks/);
    expect(html).toMatch(/<div class="num">35 mins<\/div><div class="lbl">Travel Time/);
    expect(html).toContain('<div class="val">$1,500</div>');
    expect(html).toContain('<div class="val">Relaxed</div>');
    expect(html).toContain('<div class="val">$820 per traveler</div>');
  });

  it("says when there's no budget, and leaves out the estimate it doesn't have", () => {
    const html = buildTripPdfHtml(trip(plan));
    expect(html).toContain('<div class="val">No budget set</div>');
    expect(html).toContain('<div class="val">—</div>');
    expect(html).not.toContain("per traveler");
  });

  it("gives each planned day a section, its entries in time order", () => {
    const html = buildTripPdfHtml(trip(plan));
    expect(html.match(/<section class="day">/g)).toHaveLength(2);
    expect(html).toContain('<div class="badge">D1</div>');
    expect(html).toContain('<div class="badge">D2</div>');
    expect(html).toContain("<h2>Day 2</h2>"); // a day without a stop name
    expect(html.indexOf("Café Central")).toBeLessThan(html.indexOf("Sagrada Família"));
    expect(html.indexOf("Sagrada Família")).toBeLessThan(html.indexOf("Park Güell"));
  });

  it("labels meals, must-visits, costs and travel between stops", () => {
    const html = buildTripPdfHtml(trip(plan));
    expect(html).toContain('<span class="meal-badge">Breakfast</span>');
    expect(html).toContain("Meal Break • 45 mins");
    expect(html).toContain('<span class="rating">★ 4.6</span>');
    expect(html).toContain('<span class="must">★ Must visit</span>');
    expect(html).toContain("Carrer de Mallorca 401 · ~$33");
    expect(html).toContain('<p class="facts">Free</p>');
    expect(html).toContain("<strong>10 mins walk</strong>"); // no location for the café: 10 minutes is a walk
    expect(html).toContain("<strong>25 mins drive</strong>"); // ~2.5 km apart
    expect(html).toContain("between Sagrada Família and Park Güell");
    expect(html).toContain("</svg> 9:00 AM – 11:00 AM"); // the clock is a line icon, not an emoji
    expect(html).not.toMatch(/[\u{1F300}-\u{1FAFF}]/u); // no emoji anywhere in the export
  });

  it("shows the day's weather in the traveler's unit, or says it isn't available", () => {
    const html = buildTripPdfHtml(trip(plan, { tempUnit: "C" }));
    expect(html).toContain("<strong>30°C</strong>");
    expect(html).toContain("<span>/ 20°C</span>");
    expect(html).toContain('<span class="rain">20% rain</span>');
    expect(html).toContain("Sunrise 6:20 AM");
    expect(html).toContain(iconPaths("cloud-sun")); // partly cloudy, as a line icon
    expect(html).toContain("Weather not available yet"); // day 2 has none
  });

  it("escapes trip and place text so it can't inject markup", () => {
    const html = buildTripPdfHtml(
      trip([day("2026-06-15", [activity({ name: `<img src=x onerror="alert(1)">`, summary: "Tom & Jerry's" })])], {
        name: "<script>alert('hi')</script>",
      }),
    );
    expect(html).not.toContain("<script>alert");
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("<title>&lt;script&gt;alert(&#39;hi&#39;)&lt;/script&gt;</title>");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain("Tom &amp; Jerry&#39;s");
  });
});

describe("exportTrip", () => {
  let clicked: HTMLAnchorElement[];
  let blobs: Blob[];

  beforeEach(() => {
    vi.useFakeTimers();
    clicked = [];
    blobs = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this);
    });
    URL.createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob);
      return "blob:trip";
    });
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("refuses a trip with nothing planned", async () => {
    await expect(exportTrip("ics", trip([day("2026-06-15", [])]))).rejects.toThrow("This trip doesn't have a plan to export yet.");
    await expect(exportTrip("pdf", trip([]))).rejects.toThrow("This trip doesn't have a plan to export yet.");
    expect(clicked).toHaveLength(0);
  });

  it("downloads the calendar file named after the trip, then frees its URL", async () => {
    await exportTrip("ics", trip([day("2026-06-15", [activity()])], { name: "  Barcelona Weekend!! 2026 " }));

    expect(clicked).toHaveLength(1);
    expect(clicked[0].download).toBe("barcelona-weekend-2026.ics");
    expect(clicked[0].href).toBe("blob:trip");
    expect(clicked[0].isConnected).toBe(false); // the link is removed after the click
    expect(blobs[0].type).toBe("text/calendar;charset=utf-8");

    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1000);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:trip");
  });

  it("names the file 'trip' when the name has no letters or numbers", async () => {
    await exportTrip("ics", trip([day("2026-06-15", [activity()])], { name: "🌴🌴" }));
    expect(clicked[0].download).toBe("trip.ics");
  });
});

describe("printTripPdf", () => {
  // The iframe is kept out of the document (jsdom would try to load it) and given a stand-in window.
  let frames: HTMLIFrameElement[];

  function fakeWindow() {
    const listeners: Record<string, () => void> = {};
    return {
      document: { fonts: { ready: Promise.resolve() } },
      focus: vi.fn(),
      print: vi.fn(),
      addEventListener: vi.fn((event: string, cb: () => void) => (listeners[event] = cb)),
      fire: (event: string) => listeners[event]?.(),
    };
  }

  beforeEach(() => {
    frames = [];
    vi.spyOn(document.body, "appendChild").mockImplementation(<T extends Node>(node: T) => {
      frames.push(node as unknown as HTMLIFrameElement);
      return node;
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function load(win: ReturnType<typeof fakeWindow> | null) {
    const frame = frames[0];
    Object.defineProperty(frame, "contentWindow", { value: win });
    const remove = vi.spyOn(frame, "remove");
    await (frame.onload as () => Promise<void>)();
    return { frame, remove };
  }

  it("prints the itinerary from a hidden frame and removes the frame after printing", async () => {
    const done = printTripPdf(trip([day("2026-06-15", [activity()])]));
    const frame = frames[0];
    expect(frame.tagName).toBe("IFRAME");
    expect(frame.getAttribute("aria-hidden")).toBe("true");
    expect(frame.style.visibility).toBe("hidden");
    expect(frame.srcdoc).toContain("<h1>Barcelona Weekend</h1>");

    const win = fakeWindow();
    vi.useFakeTimers();
    try {
      const { remove } = await load(win);
      await expect(done).resolves.toBeUndefined();
      expect(win.focus).toHaveBeenCalled();
      expect(win.print).toHaveBeenCalledTimes(1);
      expect(win.addEventListener).toHaveBeenCalledWith("afterprint", expect.any(Function), { once: true });

      expect(remove).not.toHaveBeenCalled(); // removing it with the dialog open would cancel the print
      win.fire("afterprint");
      vi.advanceTimersByTime(0);
      expect(remove).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("fails when the frame has no window to print from", async () => {
    const done = printTripPdf(trip([day("2026-06-15", [activity()])]));
    const { remove } = await load(null);
    await expect(done).rejects.toThrow("Couldn't open the print dialog.");
    expect(remove).toHaveBeenCalled();
  });
});
