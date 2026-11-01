import type { ReactNode } from "react";

import "mapbox-gl/dist/mapbox-gl.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // A trip link (?id=...) opens for signed-out visitors too, so public trips can be viewed without an account.
  return <RequireAuth guestQueryParam="id">{children}</RequireAuth>;
}
