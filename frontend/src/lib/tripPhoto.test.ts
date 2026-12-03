import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAX_SIDE, TARGET_BYTES, TripPhotoError, fitWithin, prepareTripPhoto } from "@/lib/tripPhoto";

// heic2any turns an iPhone's HEIC into a JPEG (libheif, in the browser); a stand-in here.
const heic2any = vi.hoisted(() => vi.fn());
vi.mock("heic2any", () => ({ default: heic2any }));
const HEIC = [0, 0, 0, 24, ...[..."ftypheic"].map((c) => c.charCodeAt(0))];

const JPEG = [0xff, 0xd8, 0xff, 0xe0];
const PNG = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

function file(bytes: number[], name = "photo.jpg", padTo = 2048): File {
  const body = new Uint8Array(Math.max(padTo, bytes.length));
  body.set(bytes);
  return new File([body], name, { type: "image/jpeg" });
}

/** jsdom can't decode or draw: stand-ins for a picture of this size, and a canvas whose JPEGs weigh `sizes` bytes. */
function fakeImage(width: number, height: number, sizes: number[]) {
  const close = vi.fn();
  vi.stubGlobal("createImageBitmap", vi.fn(async () => ({ width, height, close })));
  const drawn: { width: number; height: number }[] = [];
  let call = 0;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    return {
      fillStyle: "",
      fillRect: vi.fn(),
      // An arrow function: `this` is still the canvas being drawn on.
      drawImage: vi.fn(() => drawn.push({ width: this.width, height: this.height })),
    } as unknown as CanvasRenderingContext2D;
  } as unknown as typeof HTMLCanvasElement.prototype.getContext);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done, type) => {
    const size = sizes[Math.min(call++, sizes.length - 1)];
    done(new Blob([new Uint8Array(size)], { type }));
  });
  return { close, drawn };
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:preview");
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("prepareTripPhoto", () => {
  it("shrinks a big photo to fit, compresses it under the target, and hands back a preview", async () => {
    const { close, drawn } = fakeImage(4000, 3000, [900_000, 500_000, 200_000]);
    const photo = await prepareTripPhoto(file(JPEG));
    expect(drawn[0]).toEqual({ width: MAX_SIDE, height: 1200 });
    expect(photo.blob.size).toBeLessThanOrEqual(TARGET_BYTES);
    expect(photo.blob.type).toBe("image/jpeg");
    expect(photo.previewUrl).toBe("blob:preview");
    expect(close).toHaveBeenCalled();
  });

  it("makes the picture smaller still when the lowest quality isn't enough", async () => {
    const { drawn } = fakeImage(1600, 1000, [800_000, 700_000, 600_000, 500_000, 250_000]);
    const photo = await prepareTripPhoto(file(PNG, "photo.png"));
    expect(drawn.map((d) => d.width)).toEqual([1600, 1280]);
    expect(photo.width).toBe(1280);
  });

  it("refuses a photo that can't be compressed small enough", async () => {
    fakeImage(1600, 1000, [900_000]);
    await expect(prepareTripPhoto(file(JPEG))).rejects.toThrow(/too detailed/);
  });

  it.each([
    ["a GIF", file([0x47, 0x49, 0x46, 0x38, 0x39, 0x61], "photo.jpg"), /Only JPEG, PNG, WebP or HEIC/],
    ["an SVG named .png", file([...new TextEncoder().encode("<svg xmlns=")], "photo.png"), /Only JPEG, PNG, WebP or HEIC/],
    ["an empty file", new File([], "photo.jpg"), /empty/],
  ])("refuses %s", async (_, picked, message) => {
    await expect(prepareTripPhoto(picked)).rejects.toThrow(message);
  });

  it("refuses a file over 20 MB without reading it", async () => {
    const huge = file(JPEG);
    Object.defineProperty(huge, "size", { value: 21 * 1024 * 1024 });
    const decode = vi.fn();
    vi.stubGlobal("createImageBitmap", decode);
    await expect(prepareTripPhoto(huge)).rejects.toThrow(/over 20 MB/);
    expect(decode).not.toHaveBeenCalled();
  });

  it("refuses a photo the browser can't decode", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => Promise.reject(new Error("bad"))));
    await expect(prepareTripPhoto(file(JPEG))).rejects.toBeInstanceOf(TripPhotoError);
  });

  it("refuses a tiny picture", async () => {
    fakeImage(200, 150, [10_000]);
    await expect(prepareTripPhoto(file(JPEG))).rejects.toThrow(/too small/);
  });

  it("turns a HEIC photo into a JPEG first, then shrinks and compresses it like any other", async () => {
    const { drawn } = fakeImage(4032, 3024, [200_000]);
    heic2any.mockResolvedValue(new Blob([new Uint8Array([...JPEG, ...new Array(64).fill(0)])], { type: "image/jpeg" }));
    const photo = await prepareTripPhoto(file(HEIC, "IMG_0001.HEIC"));
    expect(heic2any).toHaveBeenCalledWith(expect.objectContaining({ toType: "image/jpeg" }));
    expect(photo.blob.type).toBe("image/jpeg");
    expect(Math.max(drawn[0].width, drawn[0].height)).toBe(MAX_SIDE);
  });

  it("says so when a HEIC photo can't be read", async () => {
    heic2any.mockRejectedValue(new Error("not a heic"));
    await expect(prepareTripPhoto(file(HEIC, "broken.heic"))).rejects.toThrow(/HEIC/);
  });
});

it("fitWithin keeps the shape and never enlarges", () => {
  expect(fitWithin(3200, 1600)).toEqual({ width: 1600, height: 800 });
  expect(fitWithin(800, 600)).toEqual({ width: 800, height: 600 });
});
