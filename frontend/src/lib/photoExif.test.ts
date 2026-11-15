import { describe, expect, it, vi } from "vitest";

import { parseJpegExif, readPhotoMetadata } from "@/lib/photoExif";
import { isHeic } from "@/lib/tripPhoto";

// exifr reads a HEIC's EXIF (an iPhone photo's); a stand-in here, with what it would find.
const exifr = vi.hoisted(() => ({
  parse: vi.fn(async () => ({ DateTimeOriginal: "2026:06:03 08:05:00" })),
  gps: vi.fn(async () => ({ latitude: 38.7139, longitude: -9.1335 })),
}));
vi.mock("exifr", () => ({ default: exifr }));

/** The start of a HEIC file: its "ftyp" box with the given brand. */
const heic = (brand = "heic") => new Blob([new Uint8Array([0, 0, 0, 24, ...[..."ftyp" + brand].map((c) => c.charCodeAt(0)), 0, 0])]);

/** A JPEG with just an EXIF block (big-endian, as many cameras write it): the date taken and, if given, GPS. */
function jpegWithExif(taken: string | null, gps?: { lat: [number, number, number]; latRef: string;
  lng: [number, number, number]; lngRef: string }): DataView {
  const bytes: number[] = [];
  const u16 = (v: number) => bytes.push((v >> 8) & 0xff, v & 0xff);
  const u32 = (v: number) => bytes.push((v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff);
  const text = (s: string) => [...s].forEach((c) => bytes.push(c.charCodeAt(0)));

  // TIFF, offsets from its start: header 8, IFD0 at 8 (2 entries = 2 + 24 + 4 = 30) -> 38: Exif IFD (1 entry = 18)
  // -> 56: GPS IFD (4 entries = 54) -> 110: the date (20 bytes) -> 130: latitude (24) -> 154: longitude (24).
  const tiff: number[] = [];
  const start = () => bytes.length;
  const at = start();
  text("MM"); u16(42); u32(8);
  u16(2);
  u16(0x8769); u16(4); u32(1); u32(38);
  u16(0x8825); u16(4); u32(1); u32(56);
  u32(0);
  u16(1);
  u16(0x9003); u16(2); u32(20); u32(110);
  u32(0);
  u16(4);
  u16(1); u16(2); u32(2); text(gps?.latRef ?? "N"); bytes.push(0, 0, 0);
  u16(2); u16(5); u32(3); u32(130);
  u16(3); u16(2); u32(2); text(gps?.lngRef ?? "E"); bytes.push(0, 0, 0);
  u16(4); u16(5); u32(3); u32(154);
  u32(0);
  text((taken ?? "0000:00:00 00:00:00").padEnd(19, " ")); bytes.push(0);
  for (const part of [...(gps?.lat ?? [0, 0, 0]), ...(gps?.lng ?? [0, 0, 0])]) {
    u32(Math.round(part * 100)); u32(100);
  }
  tiff.push(...bytes.splice(at));

  const exif = [0x45, 0x78, 0x69, 0x66, 0, 0, ...tiff];
  const length = exif.length + 2;
  const file = [0xff, 0xd8, 0xff, 0xe1, (length >> 8) & 0xff, length & 0xff, ...exif, 0xff, 0xda, 0, 2, 0xff, 0xd9];
  return new DataView(new Uint8Array(file).buffer);
}

describe("reading what a photo says about itself", () => {
  it("finds when and where it was taken", () => {
    const meta = parseJpegExif(jpegWithExif("2026:06:02 18:45:10", {
      lat: [38, 41, 30], latRef: "N", lng: [9, 12, 36], lngRef: "W" }));
    expect(meta.takenAt).toBe("2026-06-02T18:45:10");
    expect(meta.location?.lat).toBeCloseTo(38.6917, 3);
    expect(meta.location?.lng).toBeCloseTo(-9.21, 3); // west is negative
  });

  it("gives no place for an all-zero GPS, and no date for an unset clock", () => {
    const meta = parseJpegExif(jpegWithExif(null));
    expect(meta).toEqual({ takenAt: null, location: null });
  });

  it("gives nothing for a file that isn't a JPEG or has no EXIF", async () => {
    expect(parseJpegExif(new DataView(new Uint8Array([0x89, 0x50, 0x4e, 0x47]).buffer))).toEqual({ takenAt: null, location: null });
    expect(parseJpegExif(new DataView(new Uint8Array([0xff, 0xd8, 0xff, 0xda, 0, 2]).buffer)).takenAt).toBeNull();
    expect(await readPhotoMetadata(new Blob([new Uint8Array([1, 2, 3])]))).toEqual({ takenAt: null, location: null });
  });

  it("never throws on a damaged file", () => {
    const view = jpegWithExif("2026:06:02 18:45:10");
    const cut = new DataView(view.buffer.slice(0, 40));
    expect(() => parseJpegExif(cut)).not.toThrow();
  });
});

describe("HEIC photos (an iPhone's)", () => {
  it("are told apart by their first bytes, whatever they're named", async () => {
    expect(await isHeic(heic())).toBe(true);
    expect(await isHeic(heic("mif1"))).toBe(true);
    expect(await isHeic(heic("isom"))).toBe(false); // an MP4 video
    expect(await isHeic(new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])]))).toBe(false);
  });

  it("say when and where they were taken too", async () => {
    const meta = await readPhotoMetadata(heic());
    expect(meta.takenAt).toBe("2026-06-03T08:05:00");
    expect(meta.location).toEqual({ lat: 38.7139, lng: -9.1335 });
  });

  it("without GPS give just the date", async () => {
    exifr.gps.mockResolvedValueOnce(null as never);
    expect((await readPhotoMetadata(heic())).location).toBeNull();
  });
});

