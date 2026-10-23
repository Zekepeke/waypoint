export interface TripPhotoInfo {
  url: string;
  credit: string;
  creditUrl?: string;
}

export const DEFAULT_GLOBAL_PHOTO: TripPhotoInfo = {
  url: "https://images.unsplash.com/photo-1488646953014-85cb44e25828?auto=format&fit=crop&w=1200&q=80",
  credit: "Unsplash",
  creditUrl: "https://unsplash.com",
};

export function getDefaultTripPhoto(
  _destination?: string | null,
  _style?: string | null
): TripPhotoInfo {
  return DEFAULT_GLOBAL_PHOTO;
}


