import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ShareTripModal from "@/components/planning/ShareTripModal";

const updateTripVisibility = vi.fn();
const updateTripDescription = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  updateTripVisibility: (...args: unknown[]) => updateTripVisibility(...args),
  updateTripDescription: (...args: unknown[]) => updateTripDescription(...args),
}));

type Props = Partial<React.ComponentProps<typeof ShareTripModal>>;
function renderModal(props: Props = {}) {
  const onClose = props.onClose ?? vi.fn();
  render(<ShareTripModal isOpen tripId="trip-1" tripName="Barcelona Weekend" onClose={onClose} {...props} />);
  return { onClose };
}

const publicSwitch = () => screen.getByRole("switch", { name: "Anyone with the link can view" });
const listSwitch = () => screen.getByRole("switch", { name: "List in Browse Trips" });

describe("ShareTripModal", () => {
  beforeEach(() => {
    updateTripVisibility.mockReset();
    updateTripDescription.mockReset();
  });

  it("renders nothing while closed", () => {
    render(<ShareTripModal isOpen={false} tripId="trip-1" tripName="Trip" onClose={() => {}} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("lets only the owner change who can view the trip", () => {
    renderModal({ isOwner: false, tripIsPublic: true, tripIsListed: true });
    expect(publicSwitch()).toBeDisabled();
    expect(listSwitch()).toBeDisabled();
    expect(publicSwitch()).toHaveAttribute("aria-checked", "true");
    expect(screen.getAllByText("Only the trip owner can change this")).toHaveLength(3); // link, listing, description
  });

  it("makes a private trip public, showing the change while it saves", async () => {
    let resolve: (trip: unknown) => void = () => {};
    updateTripVisibility.mockReturnValue(new Promise((r) => (resolve = r)));
    const onPublicUpdated = vi.fn();
    renderModal({ isOwner: true, onPublicUpdated });

    expect(screen.getByText("Only trip members can open this trip")).toBeInTheDocument();
    expect(listSwitch()).toBeDisabled(); // only a public trip can be listed
    expect(screen.getByText("Make the trip public first")).toBeInTheDocument();

    fireEvent.click(publicSwitch());
    expect(updateTripVisibility).toHaveBeenCalledWith("trip-1", true, false);
    expect(publicSwitch()).toHaveAttribute("aria-checked", "true");
    expect(publicSwitch()).toBeDisabled(); // no second change until this one saves

    await act(async () => resolve({ isPublic: true, isSharedOnHomepage: false }));
    expect(onPublicUpdated).toHaveBeenCalledWith({ isPublic: true, isListed: false });
  });

  it("lists a public trip in Browse Trips", async () => {
    updateTripVisibility.mockResolvedValue({ isPublic: true, isSharedOnHomepage: true });
    const onPublicUpdated = vi.fn();
    renderModal({ isOwner: true, tripIsPublic: true, onPublicUpdated });

    expect(screen.getByText("Only people you send the link to can find it")).toBeInTheDocument();
    await act(async () => fireEvent.click(listSwitch()));
    expect(updateTripVisibility).toHaveBeenCalledWith("trip-1", true, true);
    expect(onPublicUpdated).toHaveBeenCalledWith({ isPublic: true, isListed: true });
  });

  it("says Browse Trips shows the plan as it was, once the listed trip's planning is finished", () => {
    renderModal({ isOwner: true, tripIsPublic: true, tripIsListed: true, tripIsPublished: true });
    expect(screen.getByText(
      "Browse Trips shows your plan as it was when you finished planning, apart from your trip")).toBeInTheDocument();
  });

  it("unlists a trip when it's made private", async () => {
    updateTripVisibility.mockResolvedValue({ isPublic: false, isSharedOnHomepage: false });
    renderModal({ isOwner: true, tripIsPublic: true, tripIsListed: true });
    expect(screen.getByText("Anyone browsing Waypoint can find this trip")).toBeInTheDocument();

    await act(async () => fireEvent.click(publicSwitch()));
    expect(updateTripVisibility).toHaveBeenCalledWith("trip-1", false, false);
  });

  it("doesn't show a private trip as listed", () => {
    renderModal({ isOwner: true, tripIsPublic: false, tripIsListed: true });
    expect(listSwitch()).toHaveAttribute("aria-checked", "false");
  });

  it("goes back to the saved value and says why when the change fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    updateTripVisibility.mockRejectedValue(new Error("Only the owner can change visibility"));
    const onPublicUpdated = vi.fn();
    renderModal({ isOwner: true, onPublicUpdated });

    await act(async () => fireEvent.click(publicSwitch()));
    expect(screen.getByText("Only the owner can change visibility")).toBeInTheDocument();
    expect(publicSwitch()).toHaveAttribute("aria-checked", "false");
    expect(publicSwitch()).toBeEnabled();
    expect(onPublicUpdated).not.toHaveBeenCalled();
  });

  it("copies the trip's link", () => {
    vi.useFakeTimers();
    try {
      const writeText = vi.fn(() => Promise.resolve());
      Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
      renderModal();

      expect(screen.getByDisplayValue(window.location.href)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Copy Link/ }));
      expect(writeText).toHaveBeenCalledWith(window.location.href);
      expect(screen.getByRole("button", { name: /Copied!/ })).toBeInTheDocument();

      act(() => vi.advanceTimersByTime(2500));
      expect(screen.getByRole("button", { name: /Copy Link/ })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("switches to the export options", () => {
    const onExport = vi.fn();
    renderModal({ onExport });
    fireEvent.click(screen.getByRole("tab", { name: "Export" }));
    expect(screen.getByRole("tab", { name: "Export" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("button", { name: /Calendar file/ }));
    expect(onExport).toHaveBeenCalledWith("ics");
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("offers member management only when the caller handles it", () => {
    const onManageMembers = vi.fn();
    renderModal({ onManageMembers });
    fireEvent.click(screen.getByRole("button", { name: "Manage members" }));
    expect(onManageMembers).toHaveBeenCalled();

    cleanup();
    renderModal();
    expect(screen.queryByRole("button", { name: "Manage members" })).not.toBeInTheDocument();
  });

  it("closes on Escape, the backdrop, the close button and Done, but not a click inside", () => {
    const { onClose } = renderModal();
    fireEvent.click(screen.getByText("Trip Link"));
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(screen.getByRole("dialog"));
    fireEvent.click(screen.getByRole("button", { name: "Close modal" }));
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalledTimes(4);
  });

  it("lets the owner write the trip's description and save it", async () => {
    updateTripDescription.mockResolvedValue({ description: "Tapas, Gaudí and the beach." });
    const onDescriptionUpdated = vi.fn();
    renderModal({ isOwner: true, tripDescription: "Old words", onDescriptionUpdated });
    const box = screen.getByRole("textbox", { name: "Trip description" });
    expect(box).toHaveValue("Old words");
    const save = screen.getByRole("button", { name: "Save description" });
    expect(save).toBeDisabled(); // nothing changed yet

    fireEvent.change(box, { target: { value: "Tapas, Gaudí and the beach." } });
    await act(async () => fireEvent.click(save));
    expect(updateTripDescription).toHaveBeenCalledWith("trip-1", "Tapas, Gaudí and the beach.");
    expect(onDescriptionUpdated).toHaveBeenCalledWith("Tapas, Gaudí and the beach.");
    expect(screen.getByText("Description saved")).toBeInTheDocument();
  });

  it("shows other members the description without letting them change it", () => {
    renderModal({ isOwner: false, tripDescription: "Owner's words" });
    expect(screen.getByRole("textbox", { name: "Trip description" })).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Save description" })).not.toBeInTheDocument();
  });

  it("is only the trip's link for someone who can just view it", () => {
    renderModal({ linkOnly: true, isOwner: false, tripIsPublic: true, onExport: vi.fn() });
    expect(screen.getByDisplayValue(window.location.href)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Copy Link/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument(); // no Export
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Trip description" })).not.toBeInTheDocument();
  });
});
