/** Central place for flow-chart destinations so pages can be retargeted in one edit. */
export const routes = {
  landing: "/",
  createAccount: "/register",
  // No separate login page yet; sign-in currently lives on the register page.
  login: "/register",
  myTrips: "/trips",
  // Trip Preview (read only) is not built yet.
  tripPreview: (id: string) => `#${id}`,
} as const;
