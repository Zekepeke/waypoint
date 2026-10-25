import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetAuth } from "@/test/authContext";
import { resetFirebaseAuth } from "@/test/firebaseAuth";
import { resetNavigation } from "@/test/navigation";

// No test should initialize the real Firebase SDK (it throws without an API key and would reach the network).
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

afterEach(() => {
  cleanup();
  resetAuth();
  resetFirebaseAuth();
  resetNavigation();
});
