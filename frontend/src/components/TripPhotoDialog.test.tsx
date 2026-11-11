import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import TripPhotoDialog from "@/components/TripPhotoDialog";
import { TripPhotoError } from "@/lib/tripPhoto";

const setTripPhoto = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  setTripPhoto: (...args: unknown[]) => setTripPhoto(...args),
}));
const prepareTripPhoto = vi.fn();
vi.mock("@/lib/tripPhoto", async (original) => ({
  ...(await original<typeof import("@/lib/tripPhoto")>()),
  prepareTripPhoto: (...args: unknown[]) => prepareTripPhoto(...args),
}));

const blob = new Blob([new Uint8Array(120 * 1024)], { type: "image/jpeg" });

function renderDialog() {
  const onSaved = vi.fn();
  const onClose = vi.fn();
  render(
    <TripPhotoDialog open tripId="trip-1" tripName="Lisbon" currentUrl="/old.jpg" onClose={onClose} onSaved={onSaved} />,
  );
  return { onSaved, onClose };
}

async function pick() {
  const input = screen.getByLabelText("Choose a trip photo");
  await act(async () => {
    fireEvent.change(input, { target: { files: [new File(["x"], "photo.jpg", { type: "image/jpeg" })] } });
  });
}

describe("TripPhotoDialog", () => {
  beforeEach(() => {
    setTripPhoto.mockReset();
    prepareTripPhoto.mockReset();
    URL.revokeObjectURL = vi.fn();
  });

  it("can't save until a photo is chosen", () => {
    renderDialog();
    expect(screen.getByRole("button", { name: "Save photo" })).toBeDisabled();
  });

  it("keeps saving off and says why when the photo fails a check", async () => {
    prepareTripPhoto.mockRejectedValue(new TripPhotoError("Only JPEG, PNG or WebP photos can be used."));
    renderDialog();
    await pick();
    expect(screen.getByRole("alert")).toHaveTextContent("Only JPEG, PNG or WebP photos can be used.");
    expect(screen.getByRole("button", { name: "Save photo" })).toBeDisabled();
    expect(setTripPhoto).not.toHaveBeenCalled();
  });

  it("previews the compressed photo and saves it", async () => {
    prepareTripPhoto.mockResolvedValue({ blob, width: 1600, height: 1000, previewUrl: "blob:new" });
    setTripPhoto.mockResolvedValue({ id: "trip-1", imageUrl: "http://api/trips/trip-1/photo?v=1" });
    const { onSaved, onClose } = renderDialog();
    await pick();
    expect(screen.getByRole("status")).toHaveTextContent("1600 × 1000, 120 KB");
    expect(screen.getByAltText("The new photo, as it will be saved")).toHaveAttribute("src", "blob:new");

    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save photo" })));
    expect(setTripPhoto).toHaveBeenCalledWith("trip-1", blob);
    expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ imageUrl: "http://api/trips/trip-1/photo?v=1" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("stays open with the reason when the backend refuses the photo", async () => {
    prepareTripPhoto.mockResolvedValue({ blob, width: 1600, height: 1000, previewUrl: "blob:new" });
    setTripPhoto.mockRejectedValue(new Error("That photo is too large. Choose a smaller one."));
    const { onSaved, onClose } = renderDialog();
    await pick();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save photo" })));
    expect(screen.getByRole("alert")).toHaveTextContent("too large");
    expect(screen.getByRole("button", { name: "Save photo" })).toBeDisabled();
    expect(onSaved).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});
