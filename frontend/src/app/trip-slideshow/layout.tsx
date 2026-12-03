import type { ReactNode } from "react";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // A trip's photos are for the people on it: always signed in.
  return <RequireAuth>{children}</RequireAuth>;
}
