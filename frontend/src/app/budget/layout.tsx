import type { ReactNode } from "react";

import RequireAuth from "@/components/auth/RequireAuth";

export default function Layout({ children }: { children: ReactNode }) {
  // Members only: a trip's expenses and balances are for the people going, never for visitors to a public trip.
  return <RequireAuth>{children}</RequireAuth>;
}
