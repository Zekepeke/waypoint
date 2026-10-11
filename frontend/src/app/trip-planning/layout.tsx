import type { ReactNode } from "react";

import "maplibre-gl/dist/maplibre-gl.css";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  return <RequireAuth>{children}</RequireAuth>;
}
