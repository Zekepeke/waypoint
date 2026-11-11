"use client";

import { useEffect, useRef, useState } from "react";

import { Button, Modal } from "@/components/ui";
import { ApiError, setTripPhoto, type TripResponse } from "@/lib/api";
import { ACCEPT_ATTRIBUTE, TripPhotoError, prepareTripPhoto, type PreparedPhoto } from "@/lib/tripPhoto";

export interface TripPhotoDialogProps {
  open: boolean;
  tripId: string;
  tripName: string;
  /** The photo the trip has now, shown until a new one is chosen. */
  currentUrl: string;
  onClose: () => void;
  onSaved: (trip: TripResponse) => void;
}

function formatKb(bytes: number): string {
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/**
 * Change a trip's photo: pick one, see it as it will be saved (shrunk and compressed, lib/tripPhoto.ts), then save.
 * Saving stays off until there's a photo that passed every check, and if the backend refuses it the trip keeps its
 * photo and the dialog says why.
 */
export default function TripPhotoDialog({ open, tripId, tripName, currentUrl, onClose, onSaved }: TripPhotoDialogProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [prepared, setPrepared] = useState<PreparedPhoto | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The preview's object URL lives until another photo replaces it or the dialog goes away.
  useEffect(() => () => {
    if (prepared) URL.revokeObjectURL(prepared.previewUrl);
  }, [prepared]);

  function reset() {
    setPrepared(null);
    setError(null);
    setPreparing(false);
    setSaving(false);
    if (inputRef.current) inputRef.current.value = "";
  }

  function close() {
    if (saving) return;
    reset();
    onClose();
  }

  async function choose(file: File | undefined) {
    setPrepared(null);
    setError(null);
    if (!file) return;
    setPreparing(true);
    try {
      setPrepared(await prepareTripPhoto(file));
    } catch (err) {
      setError(err instanceof TripPhotoError ? err.message : "We couldn't use that photo. Try another one.");
    } finally {
      setPreparing(false);
    }
  }

  async function save() {
    if (!prepared || error) return;
    setSaving(true);
    try {
      const trip = await setTripPhoto(tripId, prepared.blob);
      onSaved(trip);
      reset();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Couldn't save the photo.");
      setSaving(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title="Change trip photo"
      description={tripName}
      busy={saving}
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={saving}>Cancel</Button>
          <Button onClick={save} disabled={!prepared || Boolean(error) || preparing || saving} loading={saving}>
            Save photo
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="relative overflow-hidden rounded-xl border border-border bg-surface-muted" style={{ aspectRatio: "16 / 10" }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={prepared?.previewUrl ?? currentUrl}
            alt={prepared ? "The new photo, as it will be saved" : "The trip's current photo"}
            className="absolute inset-0 h-full w-full object-cover"
          />
          {preparing && (
            <div className="absolute inset-0 flex items-center justify-center bg-surface/70 text-xs font-medium text-ink">
              Compressing…
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="wp-button wp-button--secondary wp-button--sm cursor-pointer">
            {prepared ? "Choose another" : "Choose a photo"}
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT_ATTRIBUTE}
              className="sr-only"
              aria-label="Choose a trip photo"
              disabled={saving}
              onChange={(e) => void choose(e.target.files?.[0])}
            />
          </label>
          <p className="text-[11px] text-muted">JPEG, PNG or WebP. It&apos;s resized and compressed before saving.</p>
        </div>

        {prepared && !error && (
          <p className="text-xs text-muted" role="status">
            Ready to save: {prepared.width} × {prepared.height}, {formatKb(prepared.blob.size)}
          </p>
        )}
        {error && (
          <p className="text-xs text-rose-600" role="alert">
            {error}
          </p>
        )}
      </div>
    </Modal>
  );
}
