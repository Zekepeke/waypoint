/**
 * Stand-in for `next/navigation`. In a test file:
 *
 *   vi.mock("next/navigation", () => import("@/test/navigation"));
 *
 * then `import { router, setPathname } from "@/test/navigation"` to drive and assert on it.
 */
import { vi } from "vitest";

export const router = {
  push: vi.fn(),
  replace: vi.fn(),
  back: vi.fn(),
  forward: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
};

let pathname = "/";
let search = "";

/** Sets what `usePathname()` returns. `search` is the query string, with or without the leading "?". */
export function setPathname(next: string, query = "") {
  pathname = next;
  search = query.replace(/^\?/, "");
  window.history.replaceState(null, "", search ? `${next}?${search}` : next);
}

export function resetNavigation() {
  pathname = "/";
  search = "";
  window.history.replaceState(null, "", "/");
}

export const useRouter = () => router;
export const usePathname = () => pathname;
export const useSearchParams = () => new URLSearchParams(search);
