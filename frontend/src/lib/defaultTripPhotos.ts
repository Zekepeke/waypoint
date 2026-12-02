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

/** The same photo for every trip for now: the destination and style are taken for picking one by them later. */
export function getDefaultTripPhoto(destination?: string | null, style?: string | null): TripPhotoInfo {
  void destination;
  void style;
  return DEFAULT_GLOBAL_PHOTO;
}


