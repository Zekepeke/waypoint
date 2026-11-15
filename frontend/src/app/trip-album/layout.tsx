import type { ReactNode } from "react";

import "mapbox-gl/dist/mapbox-gl.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // A trip's shared album is for the people on it: always signed in.
  return <RequireAuth>{children}</RequireAuth>;
}
