/** Central place for flow-chart destinations so pages can be retargeted in one edit. */
export const routes = {
  landing: "/",
  createAccount: "/register",
  login: "/login",
  myTrips: "/trips",
  completeProfile: "/complete-profile",
  // Trip Preview (read only) is not built yet.
  tripPreview: (id: string) => `#${id}`,
} as const;
