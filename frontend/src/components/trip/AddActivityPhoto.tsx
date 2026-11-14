"use client";

import { useRef, useState } from "react";

import type { TripLocation } from "@/components/planning/types";
import { ApiError, addAlbumPhoto, type AlbumLocation, type AlbumPhoto } from "@/lib/api";
import { prepareAlbumPhoto } from "@/lib/albumPhoto";
import { getNormalizedCoords } from "@/lib/mapCache";
import { ACCEPT_ATTRIBUTE, TripPhotoError } from "@/lib/tripPhoto";

/** Where an activity is, as an album photo's place: its name, its id, and where on the map. */
export function activityLocation(place: TripLocation): AlbumLocation {
  const at = getNormalizedCoords(place);
  return { name: place.name, placeId: place.placeId ?? null, lat: at?.lat ?? null, lng: at?.lng ?? null };
}

/**
 * Photos of one activity, added to the trip's shared album from its card: tagged with the activity's day and place,
 * whatever the photo itself says (its date and GPS aren't used). Checked and compressed like any album photo
 * (lib/albumPhoto.ts), one at a time, and handed to the page (`onAdded`) so its Photos tab shows them at once.
 */
export default function AddActivityPhoto({ tripId, place, onAdded }: {
  tripId: string;
  place: TripLocation;
  onAdded?: (photo: AlbumPhoto) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [state, setState] = useState<{ busy: boolean; added: number; error: string | null }>({
    busy: false, added: 0, error: null,
  });

  async function upload(files: FileList) {
    setState({ busy: true, added: 0, error: null });
    let added = 0;
    for (const file of Array.from(files)) {
      try {
        const photo = await prepareAlbumPhoto(file);
        URL.revokeObjectURL(photo.previewUrl); // no preview here: it goes straight into the album
        const saved = await addAlbumPhoto(tripId, photo.blob, {
          day: place.dayNumber ?? null, takenAt: null, location: activityLocation(place), caption: "",
        });
        added += 1;
        onAdded?.(saved);
      } catch (err) {
        setState({
          busy: false, added,
          error: err instanceof TripPhotoError || err instanceof ApiError ? err.message : "That photo couldn't be added. Try another one.",
        });
        return;
      }
    }
    setState({ busy: false, added, error: null });
  }

  return (
    <div className="wp-activity-photo">
      <input
        ref={input}
        type="file"
        accept={ACCEPT_ATTRIBUTE}
        multiple
        className="sr-only"
        aria-label={`Choose photos of ${place.name}`}
        onChange={(e) => {
          if (e.target.files?.length) void upload(e.target.files);
          e.target.value = "";
        }}
      />
      <button type="button" className="wp-activity-photo-add" disabled={state.busy}
        onClick={() => input.current?.click()} aria-label={`Add a photo of ${place.name}`}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
          strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        {state.busy ? "Adding…" : "Add photo"}
      </button>
      {(state.added > 0 || state.error) && (
        <p className="wp-activity-photo-status" role={state.error ? "alert" : "status"}
          style={state.error ? { color: "var(--color-error)" } : undefined}>
          {state.error ?? `${state.added} added to the album`}
        </p>
      )}
    </div>
  );
}
