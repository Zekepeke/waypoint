"use client";

import { useEffect, useState } from "react";
import { albumImage } from "@/lib/albumPhoto";
import type { AlbumPhoto } from "@/lib/api";

export default function AlbumImage({
  tripId,
  photo,
  size = "thumb",
  className,
  alt = "",
}: {
  tripId: string;
  photo: AlbumPhoto;
  size?: "thumb" | "full";
  className?: string;
  alt?: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    albumImage(tripId, photo.id, size).then(
      (url) => live && setSrc(url),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [tripId, photo.id, size]);

  if (failed) return <div className={`wp-album-missing ${className ?? ""}`}>Couldn&apos;t load this photo</div>;
  if (!src) return <div className={`wp-skeleton ${className ?? ""}`} aria-hidden="true" />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} className={className} />;
}
