export interface TripPhotoInfo {
  url: string;
  credit: string;
  creditUrl?: string;
}

const DEFAULT_TRIP_PHOTOS: Array<{
  keywords: string[];
  photo: TripPhotoInfo;
}> = [
  {
    keywords: ["spain", "barcelona", "madrid", "sevilla", "valencia", "ibiza", "mallorca"],
    photo: {
      url: "https://images.unsplash.com/photo-1583422409516-2895a77efded?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["japan", "tokyo", "kyoto", "osaka", "hokkaido"],
    photo: {
      url: "https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["italy", "italia", "rome", "amalfi", "positano", "como", "venice", "florence", "milan", "tuscany"],
    photo: {
      url: "https://images.unsplash.com/photo-1533105079780-92b9be482077?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["france", "paris", "nice", "provence", "lyon", "bordeaux"],
    photo: {
      url: "https://images.unsplash.com/photo-1502602898657-3e91760cbb34?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["london", "uk", "england", "scotland", "edinburgh", "britain"],
    photo: {
      url: "https://images.unsplash.com/photo-1513635269975-59663e0ac1ad?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["new york", "nyc", "california", "los angeles", "san francisco", "chicago", "miami"],
    photo: {
      url: "https://images.unsplash.com/photo-1496442226666-8d4d0e62e6e9?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["beach", "coast", "coastal", "island", "sea", "ocean", "tropical", "caribbean", "hawaii"],
    photo: {
      url: "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["road", "drive", "road trip", "highway", "route"],
    photo: {
      url: "https://images.unsplash.com/photo-1469854523086-cc02fe5d8800?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["mountain", "hike", "hiking", "outdoor", "nature", "alps", "patagonia", "national park", "adventure"],
    photo: {
      url: "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["desert", "sahara", "marrakech", "morocco", "dubai", "dune"],
    photo: {
      url: "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
  {
    keywords: ["culture", "cultural", "historic", "heritage", "museum", "ancient"],
    photo: {
      url: "https://images.unsplash.com/photo-1552832230-c0197dd311b5?auto=format&fit=crop&w=1200&q=80",
      credit: "Unsplash",
      creditUrl: "https://unsplash.com",
    },
  },
];

const DEFAULT_GLOBAL_PHOTO: TripPhotoInfo = {
  url: "https://images.unsplash.com/photo-1488646953014-85cb44e25828?auto=format&fit=crop&w=1200&q=80",
  credit: "Unsplash",
  creditUrl: "https://unsplash.com",
};

export function getDefaultTripPhoto(
  destination?: string | null,
  style?: string | null
): TripPhotoInfo {
  const lower = `${destination || ""} ${style || ""}`.toLowerCase();
  for (const entry of DEFAULT_TRIP_PHOTOS) {
    if (entry.keywords.some((kw) => lower.includes(kw))) {
      return entry.photo;
    }
  }
  return DEFAULT_GLOBAL_PHOTO;
}

