import type { ReactNode } from "react";

import "mapbox-gl/dist/mapbox-gl.css";
import "mapillary-js/dist/mapillary.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // Rounds, guesses and the suitcase belong to the player: signed in only.
  return <RequireAuth>{children}</RequireAuth>;
}
