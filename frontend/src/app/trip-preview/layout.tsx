import type { ReactNode } from "react";

import "mapbox-gl/dist/mapbox-gl.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // A trip preview (?id=...) opens for signed-out visitors too: public trips are browsed without an account.
  return <RequireAuth guestQueryParam="id">{children}</RequireAuth>;
}
