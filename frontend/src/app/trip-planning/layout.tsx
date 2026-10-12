import type { ReactNode } from "react";

import "mapbox-gl/dist/mapbox-gl.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  return <RequireAuth>{children}</RequireAuth>;
}
