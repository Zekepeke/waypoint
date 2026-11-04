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

/** Whether the license asks for the photographer to be named where the photo is shown (CC BY and BY-SA do; CC0 and public domain don't). */
export function needsCredit(photo: TripPhoto): boolean {
  return !/^(CC0|Public domain)/i.test(photo.license);
}

export const tripPhotos: Record<string, TripPhoto> = {
  lisbon: {
    src: "/landing/lisbon-arch.jpg",
    width: 1600,
    height: 1131,
    alt: "The Rua Augusta Arch on Lisbon's Praça do Comércio against a deep blue sky",
    credit: "Berthold Werner",
    license: "CC BY-SA 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Lisbon_Praça_do_Comércio_BW_2018-10-03_13-33-44.jpg",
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
    src: "/landing/chicago-skyline.jpg",
    width: 1600,
    height: 1200,
    alt: "The Chicago skyline across Lake Michigan under heavy clouds",
    credit: "Dough4872",
    license: "CC BY-SA 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Chicago_skyline_from_shore_of_Lake_Michigan_at_Adler_Planetarium.jpeg",
  },
  italy: {
    src: "/landing/italy-positano.jpg",
    width: 1600,
    height: 981,
    alt: "Positano's pastel houses climbing a steep hillside above the Amalfi Coast",
    credit: "Bernard Gagnon",
    license: "CC BY 4.0",
    source: "https://commons.wikimedia.org/wiki/File:Positano_(Italy)_03.jpg",
  },
  kyoto: {
    src: "/landing/kyoto.jpg",
    width: 1600,
    height: 1037,
    alt: "A path through stacked orange torii gates at Fushimi Inari Taisha, Kyoto",
    credit: "Balon Greyjoy",
    license: "CC0",
    source: "https://commons.wikimedia.org/wiki/File:20181110_Fushimi_Inari_Torii_12.jpg",
  },
  yosemite: {
    src: "/landing/yosemite.jpg",
    width: 1600,
    height: 1044,
    alt: "Yosemite Valley from Tunnel View, with El Capitan on the left and Bridalveil Fall on the right",
    credit: "Diliff",
    license: "CC BY-SA 3.0",
    source: "https://commons.wikimedia.org/wiki/File:Tunnel_View,_Yosemite_Valley,_Yosemite_NP_-_Diliff.jpg",
  },
  "mexico-city": {
    src: "/landing/mexico-city.jpg",
    width: 1600,
    height: 1084,
    alt: "The Metropolitan Cathedral on the Zócalo in Mexico City, seen from the southwest",
    credit: "Daniel Case",
    license: "CC BY-SA 3.0",
    source: "https://commons.wikimedia.org/wiki/File:Mexico_City_Metropolitan_Cathedral_from_southwest.jpg",
  },
};
