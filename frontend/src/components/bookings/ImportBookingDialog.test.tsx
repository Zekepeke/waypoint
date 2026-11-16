import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ImportBookingDialog, {
  NOTHING_FOUND_MESSAGE,
} from "@/components/bookings/ImportBookingDialog";
import { ApiError, type BookingsRead, type MustVisitTripContext, type PinnedItemAdded } from "@/lib/api";

const readBookingFile = vi.fn();
const readBookingText = vi.fn();
const searchMustVisitPlaces = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  readBookingFile: (...args: unknown[]) => readBookingFile(...args),
  readBookingText: (...args: unknown[]) => readBookingText(...args),
  searchMustVisitPlaces: (...args: unknown[]) => searchMustVisitPlaces(...args),
}));

const CONTEXT: MustVisitTripContext = { tripType: "destination", stops: [] };
const LOCATED = { name: "Le Comptoir", address: "9 Carrefour de l'Odéon", lat: 48.85, lng: 2.34, placeId: "osm_1" };

const DINNER: BookingsRead = {
  bookings: [{
    type: "restaurant", title: "Dinner at Le Comptoir", date: "2026-11-03", startTime: "19:30", endTime: "21:00",
    confirmationNumber: "ABC123", venue: LOCATED,
  }],
};

function added(title: string): PinnedItemAdded {
  return {
    item: {
      id: "p1", title, date: "2026-11-03", startTime: "19:30", endTime: "21:00", venue: LOCATED, kind: "booking",
      addedBy: "u1", addedAt: "2026-11-01T00:00:00Z", flagged: false,
    },
    version: 4,
    displaced: [{ name: "Musée Rodin", startTime: "19:00", endTime: "20:30", reason: "suggested" }],
    warnings: [],
  };
}

const onSave = vi.fn();
const onSaved = vi.fn();

function open() {
  render(
    <ImportBookingDialog open onClose={() => {}} tripId="trip-1" tripStart="2026-11-02" tripEnd="2026-11-05"
                         searchContext={CONTEXT} onSave={onSave} onSaved={onSaved} />,
  );
}

async function pasteAndRead(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("tab", { name: "Paste email text" }));
  await user.type(screen.getByLabelText("Confirmation email"), "Your table at Le Comptoir");
  await user.click(screen.getByRole("button", { name: "Read confirmation" }));
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("ImportBookingDialog", () => {
  it("reads pasted email text and shows every detail found, editable", async () => {
    readBookingText.mockResolvedValue(DINNER);
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    expect(readBookingText).toHaveBeenCalledWith("trip-1", "Your table at Le Comptoir");
    expect(screen.getByRole("button", { name: "Restaurant", pressed: true })).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Dinner at Le Comptoir");
    expect(screen.getByText("Le Comptoir")).toBeInTheDocument();
    expect(screen.getByLabelText("Date")).toHaveValue("2026-11-03");
    expect(screen.getByLabelText("Starts")).toHaveValue("19:30");
    expect(screen.getByLabelText("Ends")).toHaveValue("21:00");
    expect(screen.getByLabelText("Confirmation number")).toHaveValue("ABC123");
  });

  it("saves the corrected booking and lists what moved to make room", async () => {
    readBookingText.mockResolvedValue(DINNER);
    onSave.mockResolvedValue(added("Dinner at Le Comptoir"));
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    const start = screen.getByLabelText("Starts");
    await user.clear(start);
    await user.type(start, "20:00");
    await user.click(screen.getByRole("button", { name: "Add to plan" }));

    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ startTime: "20:00", confirmationNumber: "ABC123" }));
    expect(onSaved).toHaveBeenCalledOnce();
    const done = screen.getByTestId("booking-done");
    expect(within(done).getByText("Moved Musée Rodin to suggestions.")).toBeInTheDocument();
  });

  it("says a date outside the trip and adds nothing", async () => {
    readBookingText.mockResolvedValue({ bookings: [{ ...DINNER.bookings[0], date: "2026-11-09" }] });
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    expect(screen.getByText("Nov 9 isn't one of this trip's days (Nov 2 to Nov 5).")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add to plan" }));
    expect(onSave).not.toHaveBeenCalled();
  });

  it("says when a confirmation can't be read, and stays on the upload step", async () => {
    readBookingText.mockRejectedValue(new ApiError(422, "UNREADABLE_FILE", "That PDF couldn't be read."));
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    expect(screen.getByRole("alert")).toHaveTextContent("That PDF couldn't be read.");
    expect(screen.getByRole("button", { name: "Read confirmation" })).toBeInTheDocument();
  });

  it("says when nothing bookable was found", async () => {
    readBookingText.mockResolvedValue({ bookings: [] });
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);
    expect(screen.getByRole("alert")).toHaveTextContent(NOTHING_FOUND_MESSAGE);
  });

  it("refuses a file that isn't a PDF or screenshot before uploading it", async () => {
    const user = userEvent.setup({ applyAccept: false });
    open();
    await user.upload(screen.getByLabelText("Confirmation file"), new File(["x"], "notes.txt", { type: "text/plain" }));
    expect(screen.getByRole("alert")).toHaveTextContent("PDF or a screenshot");
    expect(screen.getByRole("button", { name: "Read confirmation" })).toBeDisabled();
    expect(readBookingFile).not.toHaveBeenCalled();
  });

  it("finds the place when the confirmation's name wasn't matched, and saves once it's picked", async () => {
    readBookingText.mockResolvedValue({ bookings: [{ ...DINNER.bookings[0], venue: { name: "Le Comptoir" } }] });
    searchMustVisitPlaces.mockResolvedValue({
      items: [{ ...LOCATED, location: { lat: 48.85, lng: 2.34 }, types: [], hint: "In Paris" }],
      outside: [],
    });
    onSave.mockResolvedValue(added("Dinner at Le Comptoir"));
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    expect(searchMustVisitPlaces).toHaveBeenCalledWith(CONTEXT, "Le Comptoir");
    await user.click(screen.getByRole("button", { name: "Add to plan" }));
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText("Pick the matching place for Le Comptoir.")).toBeInTheDocument();

    await user.click(await screen.findByRole("button", { name: /9 Carrefour de l'Odéon/ }));
    await user.click(screen.getByRole("button", { name: "Add to plan" }));
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ venue: expect.objectContaining({ lat: 48.85 }) }));
  });

  it("saves only the bookings left ticked when a file has several", async () => {
    readBookingText.mockResolvedValue({
      bookings: [DINNER.bookings[0], { ...DINNER.bookings[0], title: "Louvre tour", type: "tour", startTime: "10:00", endTime: "12:00" }],
    });
    onSave.mockResolvedValue(added("Dinner at Le Comptoir"));
    const user = userEvent.setup();
    open();
    await pasteAndRead(user);

    await user.click(screen.getByRole("checkbox", { name: "Add Louvre tour" }));
    await user.click(screen.getByRole("button", { name: "Add to plan" }));
    expect(onSave).toHaveBeenCalledOnce();
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ title: "Dinner at Le Comptoir" }));
  });
});
