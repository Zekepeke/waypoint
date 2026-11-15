/**
 * What a photo says about itself, from its EXIF metadata: when it was taken and where (GPS), to fill in a shared
 * album photo's day and place before it's uploaded. JPEG (read here) and HEIC, an iPhone's (read by exifr, loaded only
 * for one); a PNG or WebP, or a photo without EXIF, gives nothing and the traveler picks. Read before the photo is compressed (the
 * browser's re-encoding drops the metadata, which also keeps the GPS out of the uploaded file).
 */

export interface PhotoMetadata {
  /** When it was taken, as the camera's clock read it ("2026-06-01T09:30:00", no time zone: the camera has none). */
  takenAt: string | null;
  /** Where, when the camera recorded it. */
  location: { lat: number; lng: number } | null;
}

const NONE: PhotoMetadata = { takenAt: null, location: null };
const EXIF_IFD = 0x8769;
const GPS_IFD = 0x8825;
const DATE_TIME_ORIGINAL = 0x9003;
const DATE_TIME = 0x0132;

/** Reads the EXIF block of a JPEG (its APP1 segment) for the date taken and GPS. Never throws: a file it can't read
 * gives nothing. */
export async function readPhotoMetadata(file: Blob): Promise<PhotoMetadata> {
  try {
    const { isHeic } = await import("@/lib/tripPhoto");
    if (await isHeic(file)) return await readHeic(file);
    // EXIF sits near the start: the first 256 KB holds it in any camera's file.
    return parseJpegExif(new DataView(await file.slice(0, 256 * 1024).arrayBuffer()));
  } catch {
    return NONE;
  }
}

/** Never throws: a cut-off or damaged file gives nothing. */
export function parseJpegExif(view: DataView): PhotoMetadata {
  try {
    return parseJpeg(view);
  } catch {
    return NONE;
  }
}

function parseJpeg(view: DataView): PhotoMetadata {
  if (view.byteLength < 4 || view.getUint16(0) !== 0xffd8) return NONE;
  let offset = 2;
  while (offset + 4 <= view.byteLength) {
    if (view.getUint8(offset) !== 0xff) return NONE;
    const marker = view.getUint8(offset + 1);
    const length = view.getUint16(offset + 2);
    if (marker === 0xe1 && ascii(view, offset + 4, 6) === "Exif\0\0") return parseTiff(view, offset + 10);
    if (marker === 0xda) return NONE; // the picture itself starts: no EXIF before it
    offset += 2 + length;
  }
  return NONE;
}

function ascii(view: DataView, start: number, length: number): string {
  let text = "";
  for (let i = 0; i < length && start + i < view.byteLength; i++) text += String.fromCharCode(view.getUint8(start + i));
  return text;
}

interface Entry {
  type: number;
  count: number;
  /** Where the value is: in the entry itself when it fits in 4 bytes, else at the offset it holds. */
  valueAt: number;
}

function parseTiff(view: DataView, tiff: number): PhotoMetadata {
  const little = ascii(view, tiff, 2) === "II";
  const u16 = (at: number) => view.getUint16(at, little);
  const u32 = (at: number) => view.getUint32(at, little);

  const ifd = (at: number): Map<number, Entry> => {
    const entries = new Map<number, Entry>();
    const count = u16(at);
    for (let i = 0; i < count; i++) {
      const e = at + 2 + i * 12;
      const type = u16(e + 2);
      const n = u32(e + 4);
      const size = ({ 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8 } as Record<number, number>)[type] ?? 1;
      entries.set(u16(e), { type, count: n, valueAt: size * n > 4 ? tiff + u32(e + 8) : e + 8 });
    }
    return entries;
  };
  const text = (entry?: Entry) => (entry ? ascii(view, entry.valueAt, entry.count).replace(/\0+$/, "") : null);
  const rationals = (entry?: Entry): number[] | null => {
    if (!entry || entry.type !== 5) return null;
    return Array.from({ length: entry.count }, (_, i) => {
      const denominator = u32(entry.valueAt + i * 8 + 4);
      return denominator ? u32(entry.valueAt + i * 8) / denominator : 0;
    });
  };

  const main = ifd(tiff + u32(tiff + 4));
  const exifAt = main.get(EXIF_IFD);
  const exif = exifAt ? ifd(tiff + u32(exifAt.valueAt)) : new Map<number, Entry>();
  const taken = toIso(text(exif.get(DATE_TIME_ORIGINAL)) ?? text(main.get(DATE_TIME)));

  let location: PhotoMetadata["location"] = null;
  const gpsAt = main.get(GPS_IFD);
  if (gpsAt) {
    const gps = ifd(tiff + u32(gpsAt.valueAt));
    const lat = degrees(rationals(gps.get(2)), text(gps.get(1)));
    const lng = degrees(rationals(gps.get(4)), text(gps.get(3)));
    if (lat !== null && lng !== null && Math.abs(lat) <= 90 && Math.abs(lng) <= 180 && (lat !== 0 || lng !== 0)) {
      location = { lat, lng };
    }
  }
  return { takenAt: taken, location };
}

/** EXIF's "2026:06:01 09:30:00" as "2026-06-01T09:30:00"; null for anything else (an unset clock is all zeros). */
function toIso(value: string | null): string | null {
  const m = value?.match(/^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/);
  if (!m || m[1] === "0000") return null;
  return `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:${m[6]}`;
}

function degrees(dms: number[] | null, ref: string | null): number | null {
  if (!dms || dms.length < 3) return null;
  const value = dms[0] + dms[1] / 60 + dms[2] / 3600;
  return ref === "S" || ref === "W" ? -value : value;
}

/** A HEIC photo's date taken and GPS (exifr reads its EXIF; the camera's clock as written, with no time zone). */
async function readHeic(file: Blob): Promise<PhotoMetadata> {
  const exifr = (await import("exifr")).default;
  const [tags, gps] = await Promise.all([
    exifr.parse(file, { pick: ["DateTimeOriginal", "CreateDate"], reviveValues: false }).catch(() => null),
    exifr.gps(file).catch(() => null),
  ]);
  const raw = (tags?.DateTimeOriginal ?? tags?.CreateDate) as string | undefined;
  const lat = gps?.latitude;
  const lng = gps?.longitude;
  const located = typeof lat === "number" && typeof lng === "number" && Number.isFinite(lat) && Number.isFinite(lng)
    && Math.abs(lat) <= 90 && Math.abs(lng) <= 180 && (lat !== 0 || lng !== 0);
  return { takenAt: toIso(typeof raw === "string" ? raw : null), location: located ? { lat, lng } : null };
}
