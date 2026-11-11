import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { BrowsePageQuery, BrowseTrip, NoSuggestionsReason } from "@/lib/api";
import { signedIn, signedOut } from "@/test/authContext";

// The server pages through the listed trips (backend/app/services/browse.py): these stand in for it, with the same
// sections and paging, so the tests can see what the page asks for and when.
const browseTripsPage = vi.fn<(q: BrowsePageQuery) => Promise<{ items: BrowseTrip[]; nextCursor: string | null }>>();
const browseSuggested = vi.fn<(q: { q?: string }) => Promise<{
  items: { trip: BrowseTrip; reason: string }[]; nextOffset: number | null; why: NoSuggestionsReason | null;
}>>();
vi.mock("@/lib/api", () => ({
  browseTripsPage: (q: BrowsePageQuery) => browseTripsPage(q),
  browseSuggested: (q: { q?: string }) => browseSuggested(q),
}));
vi.mock("@/context/AuthContext", () => import("@/test/authContext"));

import BrowseTripsPage from "@/app/browse/page";

function trip(id: string, name: string, ownerUsername: string | null, overrides: Partial<BrowseTrip> = {}): BrowseTrip {
  return {
    id, name, tripType: "destination", startDate: "2000-01-03", endDate: "2000-01-05",
    destinationSummary: "Lisbon, Portugal", ownerUsername, pace: "moderate", styles: ["food"],
    imageUrl: null, imageCredit: null, updatedAt: "2026-05-01T00:00:00Z", ...overrides,
  } as BrowseTrip;
}

let listed: BrowseTrip[] = [];
const isTeam = (t: BrowseTrip) => t.ownerUsername === "Waypoint_Originals";

beforeEach(() => {
  signedOut();
  listed = [trip("a", "Lisbon in Three Days", "Waypoint_Originals"), trip("b", "My Lisbon Weekend", "maria")];
  browseTripsPage.mockReset();
  browseTripsPage.mockImplementation(async (q) => {
    const inSection = listed
      .filter((t) => (q.section === "curated" ? isTeam(t) : q.section === "community" ? !isTeam(t) : true))
      .filter((t) => !q.q || t.name.toLowerCase().includes(q.q.toLowerCase()))
      .filter((t) => !q.styles?.length || t.styles.some((s) => q.styles!.includes(s)));
    const start = q.cursor ? Number(q.cursor) : 0;
    const items = inSection.slice(start, start + (q.limit ?? 12));
    return { items, nextCursor: start + items.length < inSection.length ? String(start + items.length) : null };
  });
  browseSuggested.mockReset();
  browseSuggested.mockResolvedValue({ items: [], nextOffset: null, why: "signed_out" });
});

const TABS = { suggested: /^Suggested for You/, curated: /^Curated/, community: /^Community/ };

/** Switch to a section's tab and hand back its panel (the others are hidden). */
async function view(which: keyof typeof TABS): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("tab", { name: TABS[which] }));
  return document.getElementById(`browse-${which}`) as HTMLElement;
}

describe("Browse Trips loads a page at a time", () => {
  it("asks only for the tab it shows, 12 trips at a time", async () => {
    render(<BrowseTripsPage />);
    expect(await screen.findByRole("link", { name: "Open Lisbon in Three Days" })).toBeInTheDocument();
    expect(browseTripsPage).toHaveBeenCalledTimes(1);
    expect(browseTripsPage).toHaveBeenCalledWith(expect.objectContaining({ section: "curated", limit: 12 }));
    expect(browseSuggested).not.toHaveBeenCalled(); // signed out: the curated tab opens first

    const community = within(await view("community"));
    expect(await community.findByRole("link", { name: "Open My Lisbon Weekend" })).toBeInTheDocument();
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "community" }));
  });

  it("loads the next 12 only when View more is pressed", async () => {
    listed = Array.from({ length: 30 }, (_, i) => trip(`t${i}`, `Trip number ${i + 1}`, "maria"));
    render(<BrowseTripsPage />);
    const community = within(await view("community"));
    await waitFor(() => expect(community.getAllByRole("link", { name: /^Open Trip number/ })).toHaveLength(12));
    expect(browseTripsPage.mock.calls.filter(([q]) => q.section === "community")).toHaveLength(1);

    await userEvent.click(community.getByRole("button", { name: "View more" }));
    await waitFor(() => expect(community.getAllByRole("link", { name: /^Open Trip number/ })).toHaveLength(24));
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "community", cursor: "12" }));
    await userEvent.click(community.getByRole("button", { name: "View more" }));
    await waitFor(() => expect(community.getAllByRole("link", { name: /^Open Trip number/ })).toHaveLength(30));
    expect(community.queryByRole("button", { name: "View more" })).not.toBeInTheDocument();
    expect(community.getByText("Showing 30 community trips")).toBeInTheDocument();
  });

  it("asks the server again once typing in the search pauses", async () => {
    render(<BrowseTripsPage />);
    await screen.findByRole("link", { name: "Open Lisbon in Three Days" });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search trips" }), "three");
    await waitFor(() =>
      expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "curated", q: "three" })));
    // Not once per letter.
    expect(browseTripsPage.mock.calls.filter(([q]) => q.q === "t" || q.q === "th")).toHaveLength(0);
  });

  it("asks the server again for a section's filters, leaving the other sections alone", async () => {
    listed = [trip("a", "Team Museums", "Waypoint_Originals", { styles: ["museums"] }), trip("b", "Food Week", "maria")];
    render(<BrowseTripsPage />);
    const curatedPanel = within(await view("curated"));
    await curatedPanel.findByRole("link", { name: "Open Team Museums" });
    await userEvent.click(curatedPanel.getByRole("button", { name: "Food & Dining" }));
    await waitFor(() => expect(browseTripsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: "curated", styles: ["food"] })));
    expect(await curatedPanel.findByText("No curated trips match these filters.")).toBeInTheDocument();

    const community = within(await view("community"));
    expect(await community.findByRole("link", { name: "Open Food Week" })).toBeInTheDocument();
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "community", styles: [] }));
  });

  it("offers every trip style in a section's filters, and region and budget", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    for (const name of ["Sightseeing", "Culture & Museums", "Food & Dining", "Beaches & Coast"]) {
      expect(panel.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(panel.getByRole("button", { name: /Region/ })).toBeInTheDocument();
    expect(panel.getByRole("button", { name: /Budget/ })).toBeInTheDocument();
  });

  it("filters a section by trip length, and by budget as the trip's total", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    fireEvent.change(panel.getByRole("textbox", { name: "Longest trip, days (type)" }), { target: { value: "5" } });
    fireEvent.blur(panel.getByRole("textbox", { name: "Longest trip, days (type)" }));
    await waitFor(() => expect(browseTripsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: "curated", minDays: null, maxDays: 5 })));

    await userEvent.click(panel.getByRole("button", { name: /Budget/ }));
    expect(panel.getByRole("option", { name: /Under \$1,000 total/ })).toBeInTheDocument();
    expect(panel.getByRole("option", { name: /\$3,000\+ total/ })).toBeInTheDocument();
  });

  it("heads the page with the open tab's title, shown once", async () => {
    render(<BrowseTripsPage />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Curated by the Waypoint Team");
    expect(screen.getByText("Premade trips")).toBeInTheDocument();
    await view("community");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Community Trips");
    await view("suggested");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Suggested for You");
    expect(screen.queryByText("Browse Trips")).not.toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: /Suggested for You/ })).toHaveLength(1);
  });

  it("puts Clear filters after Length, at the right of the row, once there's something to clear", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    expect(panel.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
    await userEvent.click(panel.getByRole("button", { name: "Food & Dining" }));
    const clear = await panel.findByRole("button", { name: "Clear filters" });
    const length = panel.getByRole("group", { name: "Length" });
    expect(length.nextElementSibling).toBe(clear); // right after Length, last in the controls' row
    expect(clear).toHaveClass("ml-auto"); // pushed to the row's right end
  });

  it("says why when loading fails, and retries", async () => {
    browseTripsPage.mockRejectedValueOnce(new Error("503"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<BrowseTripsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't load these trips");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("link", { name: "Open Lisbon in Three Days" })).toBeInTheDocument();
  });

  it("always shows all three tabs", async () => {
    listed = [];
    render(<BrowseTripsPage />);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(["Suggested for You", "Curated", "Community"]);
    expect(await within(await view("community")).findByText(/No travelers have listed a trip yet/)).toBeInTheDocument();
  });

  it("drops an older answer that arrives after a newer one", async () => {
    let resolveOld: (v: { items: BrowseTrip[]; nextCursor: null }) => void = () => {};
    browseTripsPage.mockImplementationOnce(() => new Promise((r) => (resolveOld = r)));
    render(<BrowseTripsPage />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search trips" }), "three");
    expect(await screen.findByRole("link", { name: "Open Lisbon in Three Days" })).toBeInTheDocument();
    await act(async () => resolveOld({ items: [trip("old", "Stale Answer", "Waypoint_Originals")], nextCursor: null }));
    expect(screen.queryByRole("link", { name: "Open Stale Answer" })).not.toBeInTheDocument();
  });
});

it("shows Curated and Community trips as compact photo cards: the creator only on community ones, no pace line", async () => {
  listed = [
    trip("a", "Team Lisbon", "Waypoint_Originals", { description: "Tiles and tarts." }),
    trip("b", "Maria's Lisbon", "maria", { description: "Fado nights." }),
  ];
  render(<BrowseTripsPage />);
  const team = await screen.findByRole("link", { name: "Open Team Lisbon" });
  expect(within(team).queryByText(/by @/)).not.toBeInTheDocument();
  expect(within(team).getByText("3 days · Destination · Waypoint team")).toBeInTheDocument();
  expect(within(team).getByText("Tiles and tarts.")).toBeInTheDocument();
  expect(within(team).queryByText(/pace/i)).not.toBeInTheDocument();

  const community = within(await view("community"));
  const maria = await community.findByRole("link", { name: "Open Maria's Lisbon" });
  expect(within(maria).getByText("3 days · Destination · by @maria")).toBeInTheDocument();
  expect(within(maria).queryByText(/pace/i)).not.toBeInTheDocument();
  expect(within(maria).getByText("View itinerary")).toBeInTheDocument();
});

describe("Suggested for You", () => {
  it("opens first for someone signed in: their list of up to 10, as large cards, with no filters or paging", async () => {
    signedIn({ preferences: { styles: ["food"] } });
    browseSuggested.mockResolvedValue({
      items: [{ trip: trip("s1", "Lisbon Food Crawl", "maria", { budgetBand: "moderate", description: "Tascas." }),
                reason: "Matches your interest in food" }],
      nextOffset: null, why: null,
    });
    render(<BrowseTripsPage />);
    const panel = within(document.getElementById("browse-suggested") as HTMLElement);
    const card = await panel.findByRole("link", { name: "Open Lisbon Food Crawl" });
    expect(screen.getByRole("tab", { name: TABS.suggested })).toHaveAttribute("aria-selected", "true");
    expect(within(card).getByText("Matches your interest in food")).toBeInTheDocument();
    expect(within(card).getByText("TOP PICK FOR YOU")).toBeInTheDocument(); // the first is the banner
    expect(within(card).getByText(/Mid-range/)).toBeInTheDocument();
    expect(within(card).queryByRole("img", { name: /^Map of/ })).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: /Region/ })).not.toBeInTheDocument();
    expect(browseTripsPage).not.toHaveBeenCalled(); // the other tabs wait until they're opened
    expect(panel.queryByRole("button", { name: "View more" })).not.toBeInTheDocument();
    expect(browseSuggested).toHaveBeenCalledTimes(1);
  });

  it("lays out the picks as a feed: a top pick, then photo cards each saying why", async () => {
    signedIn({ preferences: { styles: ["food"] } });
    browseSuggested.mockResolvedValue({
      items: [
        { trip: trip("s1", "Lisbon Food Crawl", "maria"), reason: "Matches your interest in food" },
        { trip: trip("s2", "Porto Wine Days", "Waypoint_Originals", { tripType: "road_trip" }), reason: "Your moderate pace" },
        { trip: trip("s3", "Madrid Tapas", "ana"), reason: "Matches your interest in food" },
      ],
      nextOffset: null, why: null,
    });
    render(<BrowseTripsPage />);
    const panel = within(document.getElementById("browse-suggested") as HTMLElement);
    const top = await panel.findByRole("link", { name: "Open Lisbon Food Crawl" });
    expect(within(top).getByText("TOP PICK FOR YOU")).toBeInTheDocument();
    const porto = panel.getByRole("link", { name: "Open Porto Wine Days" });
    expect(within(porto).queryByText("TOP PICK FOR YOU")).not.toBeInTheDocument();
    expect(within(porto).getByText("Your moderate pace")).toBeInTheDocument();
    // In the card's badge row, not pinned on their own (two lone badges would sit on top of each other).
    expect(within(porto).getByText("CURATED").parentElement).toHaveClass("wp-card-badges");
    expect(within(top).getByText("TOP PICK FOR YOU").parentElement).toHaveClass("wp-card-badges");
    expect(within(porto).getByText("3 days · Road trip · Waypoint team")).toBeInTheDocument();
    expect(within(porto).getByText("View itinerary")).toBeInTheDocument();
    expect(within(panel.getByRole("link", { name: "Open Madrid Tapas" })).getByText(/by @ana/)).toBeInTheDocument();

    // On the smaller cards: the trip's details, then its description, then why it's suggested, then the button.
    const madrid = panel.getByRole("link", { name: "Open Madrid Tapas" });
    const order = ["3 days · Destination · by @ana", "Matches your interest in food", "View itinerary"]
      .map((text) => within(madrid).getByText(text));
    expect(order[0].compareDocumentPosition(order[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(order[1].compareDocumentPosition(order[2]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows the curated stand-ins with why there are no picks of their own", async () => {
    browseSuggested.mockResolvedValue({
      items: [{ trip: trip("c1", "Team Lisbon", "Waypoint_Originals"), reason: "Picked by the Waypoint team to get you started" }],
      nextOffset: null, why: "signed_out",
    });
    render(<BrowseTripsPage />);
    const panel = within(await view("suggested"));
    expect(await panel.findByRole("link", { name: "Open Team Lisbon" })).toBeInTheDocument();
    expect(panel.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login?next=%2Fbrowse");
    expect(panel.getByText("Meanwhile, a few trips from the Waypoint team and other travelers:")).toBeInTheDocument();
  });

  it("says in one line that nothing matched, before the stand-ins", async () => {
    signedIn({ preferences: { styles: ["nightlife"] } });
    browseSuggested.mockResolvedValue({
      items: [{ trip: trip("c1", "Team Lisbon", "Waypoint_Originals"), reason: "Picked by the Waypoint team to get you started" }],
      nextOffset: null, why: "no_match",
    });
    render(<BrowseTripsPage />);
    const panel = within(document.getElementById("browse-suggested") as HTMLElement);
    expect(await panel.findByText(
      "No trips match your styles yet. In the meantime, check out a few trips from the Waypoint team and the community:",
    )).toBeInTheDocument();
    expect(panel.queryByText(/Check back soon/)).not.toBeInTheDocument();
    expect(panel.queryByText(/^Meanwhile/)).not.toBeInTheDocument();
  });

  it("says what to do when there's nothing at all to show", async () => {
    signedIn({ preferences: {} });
    browseSuggested.mockResolvedValue({ items: [], nextOffset: null, why: "no_taste" });
    render(<BrowseTripsPage />);
    const panel = within(document.getElementById("browse-suggested") as HTMLElement);
    expect(await panel.findByText(/Add the trip styles you like/)).toBeInTheDocument();
  });
});
