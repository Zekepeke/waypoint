/**
 * Getting a photo the traveler picked ready to be their trip's cover: checked, shrunk and compressed in the browser,
 * so what's uploaded stays small. Anything off (not a JPEG, PNG or WebP, unreadable, too small, or still too big once
 * compressed) throws a TripPhotoError, and the page doesn't let the change be saved. The backend checks it again
 * (backend/app/services/trip_photos.py: at most 400 KB and 2400 px).
 */

/** Formats a trip photo can start as, by their first bytes (never the file's name, which a renamed file gets wrong). */
const ACCEPTED = ["image/jpeg", "image/png", "image/webp"] as const;
// HEIC/HEIF (what iPhones save) is taken too: turned into a JPEG in the browser first (most browsers can't show it).
// Listed by extension as well: some systems give HEIC files no type at all.
export const ACCEPT_ATTRIBUTE = [...ACCEPTED, "image/heic", "image/heif", ".heic", ".heif"].join(",");

/** HEIC/HEIF brands, from an ISO media file's "ftyp" box. */
const HEIC_BRANDS = new Set(["heic", "heix", "hevc", "hevx", "heim", "heis", "hevm", "hevs", "mif1", "msf1", "heif"]);

/** Whether a file is a HEIC/HEIF photo, by its first bytes. */
export async function isHeic(file: Blob): Promise<boolean> {
  const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const ascii = (from: number, to: number) => String.fromCharCode(...head.slice(from, to));
  return ascii(4, 8) === "ftyp" && HEIC_BRANDS.has(ascii(8, 12));
}

/** A HEIC photo as a JPEG the browser can draw (heic2any, loaded only when one is picked). */
async function fromHeic(file: Blob): Promise<Blob> {
  try {
    const { default: heic2any } = await import("heic2any");
    const converted = await heic2any({ blob: file, toType: "image/jpeg", quality: 0.92 });
    return Array.isArray(converted) ? converted[0] : converted; // a burst or live photo: its first picture
  } catch {
    throw new TripPhotoError("We couldn't read that HEIC photo. Try exporting it as a JPEG.");
  }
}

/** The largest file we'll try to read: a phone photo is a few MB, anything far past it isn't worth decoding. */
export const MAX_SOURCE_BYTES = 20 * 1024 * 1024;
/** The photo as saved: at most this many px on its longest side, and at most TARGET_BYTES. */
export const MAX_SIDE = 1600;
export const TARGET_BYTES = 300 * 1024;
/** Shorter than this on its short side and it looks blurry on a card. */
export const MIN_SIDE = 300;

const QUALITIES = [0.85, 0.75, 0.65, 0.55];
/** After the qualities, the picture is made smaller by this much at a time, at most this many times. */
const SHRINK = 0.8;
const MAX_SHRINKS = 3;

export class TripPhotoError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "TripPhotoError";
  }
}

export interface PreparedPhoto {
  blob: Blob;
  width: number;
  height: number;
  /** For the preview; revoke it (URL.revokeObjectURL) when done. */
  previewUrl: string;
}

async function sniff(file: Blob): Promise<(typeof ACCEPTED)[number] | null> {
  const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  if (head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) return "image/jpeg";
  if ([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a].every((b, i) => head[i] === b)) return "image/png";
  const ascii = (from: number, to: number) => String.fromCharCode(...head.slice(from, to));
  if (ascii(0, 4) === "RIFF" && ascii(8, 12) === "WEBP") return "image/webp";
  return null;
}

async function decode(file: Blob): Promise<ImageBitmap> {
  try {
    return await createImageBitmap(file);
  } catch {
    throw new TripPhotoError("We couldn't read that photo. It may be damaged; try another one.");
  }
}

function encode(canvas: HTMLCanvasElement, type: string, quality: number): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, type, quality));
}

/** The longest side brought down to MAX_SIDE, keeping the shape. */
export function fitWithin(width: number, height: number, maxSide = MAX_SIDE): { width: number; height: number } {
  const scale = Math.min(1, maxSide / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/** Limits other than a cover photo's (a shared album's photos are kept larger). */
export interface PhotoLimits {
  maxSide?: number;
  targetBytes?: number;
  minSide?: number;
}

export async function prepareTripPhoto(file: File, limits: PhotoLimits = {}): Promise<PreparedPhoto> {
  const maxSide = limits.maxSide ?? MAX_SIDE;
  const targetBytes = limits.targetBytes ?? TARGET_BYTES;
  const minSide = limits.minSide ?? MIN_SIDE;
  if (file.size === 0) throw new TripPhotoError("That file is empty.");
  if (file.size > MAX_SOURCE_BYTES) {
    throw new TripPhotoError("That photo is over 20 MB. Choose a smaller one.");
  }
  const heic = await isHeic(file);
  const source: Blob = heic ? await fromHeic(file) : file;
  const kind = await sniff(source);
  if (!kind) throw new TripPhotoError("Only JPEG, PNG, WebP or HEIC photos can be used.");

  const bitmap = await decode(source);
  try {
    if (Math.min(bitmap.width, bitmap.height) < minSide) {
      throw new TripPhotoError(`That photo is too small. Choose one at least ${minSide} pixels on each side.`);
    }
    let size = fitWithin(bitmap.width, bitmap.height, maxSide);
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    if (!context) throw new TripPhotoError("This browser can't resize photos. Try another browser.");
    // A PNG with a see-through background is saved as a JPEG: give it white rather than black behind it.
    const type = "image/jpeg";

    for (let shrink = 0; shrink <= MAX_SHRINKS; shrink++) {
      canvas.width = size.width;
      canvas.height = size.height;
      context.fillStyle = "#ffffff";
      context.fillRect(0, 0, size.width, size.height);
      context.drawImage(bitmap, 0, 0, size.width, size.height);
      for (const quality of QUALITIES) {
        const blob = await encode(canvas, type, quality);
        if (!blob) throw new TripPhotoError("We couldn't compress that photo. Try another one.");
        if (blob.size <= targetBytes) {
          return { blob, width: size.width, height: size.height, previewUrl: URL.createObjectURL(blob) };
        }
      }
      size = { width: Math.round(size.width * SHRINK), height: Math.round(size.height * SHRINK) };
      if (Math.min(size.width, size.height) < minSide) break;
    }
    throw new TripPhotoError("That photo is too detailed to compress small enough. Try a different one.");
  } finally {
    bitmap.close();
  }
}
