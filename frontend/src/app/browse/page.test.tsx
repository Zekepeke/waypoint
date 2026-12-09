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
const browseCollections = vi.fn<(q: string) => Promise<{ collections: { id: string; items: BrowseTrip[]; more: boolean }[] }>>();
const rateTrip = vi.fn();
const getTripRating = vi.fn();
vi.mock("@/lib/api", () => ({
  browseTripsPage: (q: BrowsePageQuery) => browseTripsPage(q),
  browseSuggested: (q: { q?: string }) => browseSuggested(q),
  browseCollections: (q: string) => browseCollections(q),
  rateTrip: (...a: unknown[]) => rateTrip(...a),
  getTripRating: (...a: unknown[]) => getTripRating(...a),
}));
vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

import { router, setPathname } from "@/test/navigation";
import BrowseTripsPage from "@/app/browse/page";
import { forgetBrowse } from "@/lib/browseCache";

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
  forgetBrowse(); // each test starts with nothing loaded
  signedOut();
  setPathname("/browse");
  router.replace.mockReset();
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
  browseCollections.mockReset();
  browseCollections.mockResolvedValue({ collections: [] });
});

const TABS = { suggested: /^Suggested for You/, collections: /^Collections/, curated: /^Curated/, community: /^Community/ };

/** Switch to a section's tab and hand back its panel (the others are hidden). */
async function view(which: keyof typeof TABS): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("tab", { name: TABS[which] }));
  return document.getElementById(`browse-${which}`) as HTMLElement;
}

/** The open section's filters and styles, in the panel at the top of the page (beside the heading and tabs). */
function filtersOf(which: keyof typeof TABS) {
  return within(document.getElementById(`browse-${which}-filters`) as HTMLElement);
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
    await userEvent.click(filtersOf("curated").getByRole("button", { name: "Food & Dining" }));
    await waitFor(() => expect(browseTripsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: "curated", styles: ["food"] })));
    expect(await curatedPanel.findByText("No plans matching your requirements. Try planning one yourself!")).toBeInTheDocument();
    expect(curatedPanel.getByRole("link", { name: "Plan this trip" })).toHaveAttribute("href", "/trips/create?style=food");

    const community = within(await view("community"));
    expect(await community.findByRole("link", { name: "Open Food Week" })).toBeInTheDocument();
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "community", styles: [] }));
  });

  it("offers every trip style in a section's filters, and region and budget", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    for (const name of ["Sightseeing", "Culture & Museums", "Food & Dining", "Beaches & Coast"]) {
      expect(filtersOf("curated").getByRole("button", { name })).toBeInTheDocument();
    }
    expect(filtersOf("curated").getByRole("button", { name: /Region/ })).toBeInTheDocument();
    expect(filtersOf("curated").getByRole("button", { name: /Budget/ })).toBeInTheDocument();
  });

  it("filters a section by trip length, and by budget as the trip's total", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    fireEvent.change(filtersOf("curated").getByRole("textbox", { name: "Longest trip, days (type)" }), { target: { value: "5" } });
    fireEvent.blur(filtersOf("curated").getByRole("textbox", { name: "Longest trip, days (type)" }));
    await waitFor(() => expect(browseTripsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: "curated", minDays: null, maxDays: 5 })));

    await userEvent.click(filtersOf("curated").getByRole("button", { name: /Budget/ }));
    expect(filtersOf("curated").getByRole("option", { name: /Under \$1,000/ })).toBeInTheDocument();
    expect(filtersOf("curated").getByRole("option", { name: /\$3,000\+/ })).toBeInTheDocument();
  });

  it("puts the open tab's filters on the top panel with the heading and search, its styles on one scrolling line", async () => {
    render(<BrowseTripsPage />);
    await view("curated");
    const top = screen.getByRole("heading", { level: 1 }).closest(".wp-browse-top") as HTMLElement;
    expect(top).toContainElement(screen.getByRole("searchbox", { name: "Search trips" }));
    expect(top).toContainElement(screen.getByRole("group", { name: "Filter curated trips" }));
    const styles = screen.getByRole("group", { name: "Trip styles" });
    expect(styles).toHaveClass("flex-nowrap");
    expect(styles.parentElement).toHaveClass("wp-chip-scroller");
    await view("suggested"); // no filters there: the panel holds no others'
    expect(screen.queryByRole("group", { name: /^Filter / })).not.toBeInTheDocument();
  });

  it("heads the page with the open tab's title, shown once", async () => {
    render(<BrowseTripsPage />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Curated by the Waypoint Team");
    expect(screen.getByText("Premade trips expertly created from the Waypoint team")).toBeInTheDocument();
    await view("community");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Community Trips");
    expect(screen.getByText("Shared by fellow travelers in the Waypoint community")).toBeInTheDocument();
    await view("suggested");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Suggested for You");
    expect(screen.getByText("Trips we think will match your tastes")).toBeInTheDocument();
    expect(screen.queryByText("Browse Trips")).not.toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: /Suggested for You/ })).toHaveLength(1);
  });

  it("puts Sort by and then Clear filters at the right of the row, Clear once there's something to clear", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    expect(filtersOf("curated").queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
    await userEvent.click(filtersOf("curated").getByRole("button", { name: "Food & Dining" }));
    const clear = await filtersOf("curated").findByRole("button", { name: "Clear filters" });
    const sort = filtersOf("curated").getByRole("button", { name: /Sort by/ });
    const right = clear.parentElement as HTMLElement;
    expect(right).toHaveClass("ml-auto"); // pushed to the row's right end
    expect(right.contains(sort)).toBe(true);
    expect(sort.compareDocumentPosition(clear) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("sorts highest rated first by default, and asks the server again in another order", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ section: "curated", sort: "rating_desc" }));
    expect(filtersOf("curated").getByRole("button", { name: /Sort by/ })).toHaveTextContent("Rating: high to low");

    await userEvent.click(filtersOf("curated").getByRole("button", { name: /Sort by/ }));
    for (const name of ["Rating: low to high", "Price: low to high", "Price: high to low", "Length: short to long",
                        "Newest", "Oldest"]) {
      expect(filtersOf("curated").getByRole("option", { name })).toBeInTheDocument();
    }
    await userEvent.click(filtersOf("curated").getByRole("option", { name: "Price: low to high" }));
    await waitFor(() => expect(browseTripsPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ section: "curated", sort: "price_asc" })));
    expect(filtersOf("curated").queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument(); // an order isn't a filter
  });

  it("keeps the order when the filters are cleared", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("curated"));
    await panel.findByRole("link", { name: "Open Lisbon in Three Days" });
    await userEvent.click(filtersOf("curated").getByRole("button", { name: /Sort by/ }));
    await userEvent.click(filtersOf("curated").getByRole("option", { name: "Newest" }));
    await userEvent.click(filtersOf("curated").getByRole("button", { name: "Food & Dining" }));
    await userEvent.click(await filtersOf("curated").findByRole("button", { name: "Clear filters" }));
    // Back to the newest-first list without filters, loaded a moment ago (so shown from then, not asked for again).
    await waitFor(() => expect(filtersOf("curated").queryByRole("button", { name: "Clear filters" })).toBeNull());
    expect(filtersOf("curated").getByRole("button", { name: /Sort by/ })).toHaveTextContent("Newest");
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "newest" }));
    expect(browseTripsPage).toHaveBeenCalledWith(expect.objectContaining({ styles: [], sort: "newest" }));
  });

  it("shows each trip's rating on its photo's top right, and rating it opens a pop-up, not the trip", async () => {
    listed = [
      trip("a", "Team Lisbon", "Waypoint_Originals", { ratingAverage: 4.5, ratingCount: 12, imageCredit: "Jane Doe" }),
      trip("b", "Unrated Lisbon", "Waypoint_Originals"),
    ];
    render(<BrowseTripsPage />);
    const card = await screen.findByRole("link", { name: "Open Team Lisbon" });
    const tag = within(card).getByRole("button", { name: /Rated 4.5 out of 5 by 12 travelers/ });
    expect(tag).toHaveTextContent("4.5(12)");
    expect(within(screen.getByRole("link", { name: "Open Unrated Lisbon" })).getByRole("button", { name: "Rate this trip" }))
      .toHaveTextContent("Rate");
    // The credit sits right above the trip's name, in a line kept for it either way, so the name is at the same
    // height whether its photo has a credit (a found photo) or not (one of the trip's own).
    const credit = within(card).getByText("Jane Doe");
    expect(credit).toHaveClass("wp-card-credit--inline");
    const line = credit.closest(".wp-card-credit-line") as HTMLElement;
    expect(line.nextElementSibling).toBe(within(card).getByRole("heading", { name: "Team Lisbon" }));
    const unrated = screen.getByRole("link", { name: "Open Unrated Lisbon" });
    expect(unrated.querySelector(".wp-card-credit-line")).toBeEmptyDOMElement(); // no credit: the line's still there

    const followed = fireEvent.click(tag); // false: the card's link was not followed
    expect(followed).toBe(false);
    const popup = await screen.findByRole("dialog", { name: "Rate this trip" });
    expect(popup.closest("[aria-modal]")).toBeNull(); // a pop-up from the card, not an overlay
    expect(card.contains(popup)).toBe(false); // beside the link, so clicking in it doesn't open the trip
  });

  it("shows a picked rating at once and saves it in the background", async () => {
    signedIn();
    let settle: (v: unknown) => void = () => {};
    rateTrip.mockReturnValue(new Promise((r) => (settle = r)));
    getTripRating.mockResolvedValue({ myRating: null, average: 4, count: 2 });
    listed = [trip("a", "Team Lisbon", "Waypoint_Originals", { ratingAverage: 4, ratingCount: 2 })];
    render(<BrowseTripsPage />);
    await view("curated"); // signed in, it opens on Suggested for You
    const card = await screen.findByRole("link", { name: "Open Team Lisbon" });
    await userEvent.click(within(card).getByRole("button", { name: /Rated 4.0/ }));
    await userEvent.click(await screen.findByRole("radio", { name: "5 stars" }));

    expect(screen.queryByRole("dialog", { name: "Rate this trip" })).not.toBeInTheDocument(); // closed at once
    expect(within(card).getByRole("button", { name: /Rated 4.3 out of 5 by 3 travelers/ })).toBeInTheDocument();
    expect(rateTrip).toHaveBeenCalledWith("a", 5);
    await act(async () => settle({ myRating: 5, average: 4.4, count: 3 })); // the server's totals settle it
    expect(within(card).getByRole("button", { name: /Rated 4.4 out of 5 by 3 travelers/ })).toBeInTheDocument();
  });

  it("goes back to the rating it showed when saving fails, and says so", async () => {
    signedIn();
    vi.spyOn(console, "warn").mockImplementation(() => {});
    rateTrip.mockRejectedValue(new Error("offline"));
    getTripRating.mockResolvedValue({ myRating: null, average: null, count: 0 });
    listed = [trip("a", "Team Lisbon", "Waypoint_Originals")];
    render(<BrowseTripsPage />);
    await view("curated");
    const card = await screen.findByRole("link", { name: "Open Team Lisbon" });
    await userEvent.click(within(card).getByRole("button", { name: "Rate this trip" }));
    await userEvent.click(await screen.findByRole("radio", { name: "3 stars" }));
    expect(await within(card).findByRole("button", { name: /couldn't be saved/ })).toHaveTextContent("Rate");
  });

  it("says why when loading fails, and retries", async () => {
    browseTripsPage.mockRejectedValueOnce(new Error("503"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<BrowseTripsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't load these trips");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("link", { name: "Open Lisbon in Three Days" })).toBeInTheDocument();
  });

  it("always shows all four tabs, Collections between Suggested and Curated", async () => {
    listed = [];
    render(<BrowseTripsPage />);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual(
      ["Suggested for You", "Collections", "Curated", "Community"]);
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
  expect(within(team).getByText("3 days · Waypoint team")).toBeInTheDocument();
  expect(within(team).getByText("DESTINATION TRIP")).toBeInTheDocument(); // the photo's corner, not "Curated"
  expect(within(team).queryByText("CURATED")).not.toBeInTheDocument();
  expect(within(team).getByText("Tiles and tarts.")).toBeInTheDocument();
  expect(within(team).queryByText(/pace/i)).not.toBeInTheDocument();

  const community = within(await view("community"));
  const maria = await community.findByRole("link", { name: "Open Maria's Lisbon" });
  expect(within(maria).getByText("3 days · by @maria")).toBeInTheDocument();
  expect(within(maria).getByText("DESTINATION TRIP").parentElement).toHaveClass("wp-card-badges"); // community too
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
    expect(within(porto).getByText("ROAD TRIP").parentElement).toHaveClass("wp-card-badges");
    expect(within(top).getByText("TOP PICK FOR YOU").parentElement).toHaveClass("wp-card-badges");
    expect(within(porto).getByText("3 days · Waypoint team")).toBeInTheDocument();
    expect(within(porto).queryByText("CURATED")).not.toBeInTheDocument();
    expect(within(porto).getByText("View itinerary")).toBeInTheDocument();
    expect(within(panel.getByRole("link", { name: "Open Madrid Tapas" })).getByText(/by @ana/)).toBeInTheDocument();

    // On the smaller cards: the trip's details, then its description, then why it's suggested, then the button.
    const madrid = panel.getByRole("link", { name: "Open Madrid Tapas" });
    const order = ["3 days · by @ana", "Matches your interest in food", "View itinerary"]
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

describe("Browse Trips remembers what's looked at in its URL", () => {
  it("opens on the tab, search and filters a link carries", async () => {
    setPathname("/browse", "tab=curated&q=lisbon&styles=food&max=7&sort=newest");
    render(<BrowseTripsPage />);
    await waitFor(() => expect(browseTripsPage).toHaveBeenCalledWith(expect.objectContaining({
      section: "curated", q: "lisbon", styles: ["food"], maxDays: 7, sort: "newest" })));
    expect(screen.getByRole("tab", { name: TABS.curated })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("searchbox", { name: "Search trips" })).toHaveValue("lisbon");
    expect(screen.getByRole("button", { name: "Food & Dining" })).toHaveAttribute("aria-pressed", "true");
  });

  it("writes the tab and the open tab's filters to the URL as they change", async () => {
    render(<BrowseTripsPage />);
    const panel = within(await view("community"));
    await panel.findByRole("link", { name: "Open My Lisbon Weekend" });
    await userEvent.click(screen.getByRole("button", { name: "Food & Dining" }));
    await waitFor(() => expect(router.replace).toHaveBeenLastCalledWith("/browse?tab=community&styles=food", { scroll: false }));
  });

  it("ignores what a link gets wrong", async () => {
    setPathname("/browse", "tab=nowhere&region=mars&budget=lots&min=40&sort=random");
    render(<BrowseTripsPage />);
    await waitFor(() => expect(browseTripsPage).toHaveBeenCalled());
    expect(browseTripsPage).toHaveBeenLastCalledWith(expect.objectContaining({
      section: "curated", region: null, budget: null, minDays: null, sort: "rating_desc" }));
  });
});

describe("nothing matching: plan one yourself", () => {
  it("says so and links to the trip form filled in from the search and filters", async () => {
    setPathname("/browse", "tab=community&q=Kyoto&styles=food,museums&budget=budget&min=4");
    listed = [];
    render(<BrowseTripsPage />);
    expect(await screen.findByText("No plans matching your requirements. Try planning one yourself!")).toBeInTheDocument();
    const href = screen.getByRole("link", { name: "Plan this trip" }).getAttribute("href") ?? "";
    const plan = new URL(href, "http://x");
    expect(plan.pathname).toBe("/trips/create");
    expect(Object.fromEntries(plan.searchParams)).toEqual({
      destination: "Kyoto", style: "food,museums", duration: "3", budget: "900" });
  });
});

describe("Collections", () => {
  it("loads every row in one request, leaving out the empty ones", async () => {
    browseCollections.mockResolvedValue({ collections: [
      { id: "weekend", items: [trip("w", "Lisbon Weekend", "maria")], more: false },
      { id: "road", items: [trip("r", "Route 66", "Waypoint_Originals", { tripType: "road_trip" })], more: false },
    ] });
    render(<BrowseTripsPage />);
    await userEvent.click(screen.getByRole("tab", { name: TABS.collections }));
    const weekend = await screen.findByRole("region", { name: "Weekend getaways" });
    expect(within(weekend).getByRole("link", { name: "Open Lisbon Weekend" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Road trips" })).getByRole("link", { name: "Open Route 66" }))
      .toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Under $1,000" })).toBeNull(); // empty: left out
    expect(browseCollections).toHaveBeenCalledTimes(1);
    expect(browseTripsPage.mock.calls.filter(([q]) => q.section === "collection")).toHaveLength(0); // no request per row
  });

  it("shows a newer collection once a trip fits it", async () => {
    browseCollections.mockResolvedValue({ collections: [
      { id: "oceania", items: [trip("o", "Sydney & Beyond", "Waypoint_Originals")], more: false },
    ] });
    render(<BrowseTripsPage />);
    await userEvent.click(screen.getByRole("tab", { name: TABS.collections }));
    expect(await screen.findByRole("region", { name: "Down under & the Pacific" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Beach escapes" })).toBeNull(); // none of its trips yet
  });

  it("offers to plan one when no collection has trips", async () => {
    browseCollections.mockResolvedValue({ collections: [] });
    render(<BrowseTripsPage />);
    await userEvent.click(screen.getByRole("tab", { name: TABS.collections }));
    expect(await screen.findByText("No plans matching your requirements. Try planning one yourself!")).toBeInTheDocument();
  });

  it("opens a collection whole from the URL, and goes back to every row", async () => {
    setPathname("/browse", "tab=collections&collection=road");
    listed = [trip("r", "Route 66", "bob", { tripType: "road_trip" })];
    render(<BrowseTripsPage />);
    expect(await screen.findByRole("heading", { level: 2, name: "Road trips" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Open Route 66" })).toBeInTheDocument();
    // Curated trips and travelers' rated 4.6 or higher, as its row: the server's "collection" section.
    expect(browseTripsPage).toHaveBeenCalledWith(expect.objectContaining({
      section: "collection", tripType: "road_trip", sort: "rating_desc" }));
    await userEvent.click(screen.getByRole("button", { name: "← All collections" }));
    await waitFor(() => expect(router.replace).toHaveBeenLastCalledWith("/browse?tab=collections", { scroll: false }));
  });
});

describe("the top pick's price", () => {
  it("is large, bold and in the photo's bottom right corner; the other cards keep it on the place's line", async () => {
    signedIn({ preferences: { styles: ["food"] } });
    browseSuggested.mockResolvedValue({
      items: [
        { trip: trip("s1", "Lisbon Food Crawl", "maria", { costUsd: 1840 }), reason: "Because you like food" },
        { trip: trip("s2", "Madrid Tapas", "ana", { costUsd: 920 }), reason: "Because you like food" },
      ],
      nextOffset: null, why: null,
    });
    render(<BrowseTripsPage />);
    const top = await screen.findByRole("link", { name: "Open Lisbon Food Crawl" });
    const price = within(top).getByLabelText("About $1,840 per traveler");
    expect(price.parentElement).toHaveClass("absolute", "right-5"); // the bottom right corner
    expect(within(price).getByText("$1,840")).toHaveClass("font-bold", "text-4xl");
    expect(within(price).getByText("per traveler")).toBeInTheDocument();
    const other = screen.getByRole("link", { name: "Open Madrid Tapas" });
    expect(within(other).getByLabelText("About $920 per traveler")).not.toHaveClass("absolute");
  });

  it("puts the top pick's photo credit right above its price", async () => {
    signedIn({ preferences: { styles: ["food"] } });
    browseSuggested.mockResolvedValue({
      items: [{ trip: trip("s1", "Lisbon Food Crawl", "maria", { costUsd: 1840, imageCredit: "Jane Doe" }),
                reason: "Because you like food" }],
      nextOffset: null, why: null,
    });
    render(<BrowseTripsPage />);
    const top = await screen.findByRole("link", { name: "Open Lisbon Food Crawl" });
    const corner = within(top).getByLabelText("About $1,840 per traveler").parentElement as HTMLElement;
    expect(corner).toHaveClass("items-end"); // aligned right
    expect(corner.firstElementChild).toHaveTextContent("Jane Doe");
    expect(corner.lastElementChild).toHaveAccessibleName("About $1,840 per traveler");
  });
});

