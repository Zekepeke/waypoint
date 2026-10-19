/**
 * Real photos for the premade trips, localized in `public/landing/` and resized to 1600px wide.
 * All come from Wikimedia Commons; the CC BY / BY-SA ones must keep their credit visible (see Browse).
 */
export interface TripPhoto {
  src: string;
  width: number;
  height: number;
  alt: string;
  credit: string;
  license: string;
  source: string;
}

export const tripPhotos: Record<string, TripPhoto> = {
  lisbon: {
    src: "/landing/lisbon.jpg",
    width: 1600,
    height: 1066,
    alt: "A yellow tram climbing past Largo de Santa Luzia in Alfama, Lisbon",
    credit: "Ingo Mehling",
    license: "CC BY-SA 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Lissabon_-_Alfama_-_Largo_Santa_Luzia_-_Streetcar_-_1.jpg",
  },
  pch: {
    src: "/landing/pch.jpg",
    width: 1600,
    height: 1066,
    alt: "Bixby Creek Bridge spanning a canyon above the Pacific on Highway 1, Big Sur",
    credit: "King of Hearts",
    license: "CC BY-SA 3.0",
    source: "https://commons.wikimedia.org/wiki/File:Bixby_Creek_Bridge_May_2011_001.jpg",
  },
  smokies: {
    src: "/landing/smokies.jpg",
    width: 1600,
    height: 1066,
    alt: "Sunrise over layered ridges from the Oconaluftee Valley Overlook, Great Smoky Mountains",
    credit: "Thom McManus, NPS",
    license: "Public domain",
    source: "https://commons.wikimedia.org/wiki/File:Oconaluftee_Valley_Overlook_sunrise,_April_2018--Thom_McManus_(27493188788).jpg",
  },
  tokyo: {
    src: "/landing/tokyo.jpg",
    width: 1600,
    height: 1066,
    alt: "Lantern-lit food stalls along Omoide Yokocho alley in Shinjuku, Tokyo",
    credit: "MaedaAkihiko",
    license: "CC BY-SA 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Shinjuku-West_Omoide-Yokocho.jpg",
  },
  route66: {
    src: "/landing/route66.jpg",
    width: 1600,
    height: 1066,
    alt: "Historic Route 66 road sign in Williams, Arizona",
    credit: "Hermann Luyken",
    license: "CC0",
    source: "https://commons.wikimedia.org/wiki/File:2012.09.11.173138_Sign_W_Route_66_Williams_Arizona_USA.jpg",
  },
  chicago: {
    src: "/landing/chicago.jpg",
    width: 1600,
    height: 1129,
    alt: "The Chicago skyline rising along the Chicago River",
    credit: "Spatms",
    license: "CC BY-SA 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Chicago_Skyline_on_the_Chicago_River.jpg",
  },
};
