import { afterEach, describe, expect, it, vi } from "vitest";

async function loadWith(env: { url?: string; nodeEnv: string }): Promise<string> {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", env.url ?? "");
  vi.stubEnv("NODE_ENV", env.nodeEnv);
  return (await import("@/lib/apiBaseUrl")).API_BASE_URL;
}

describe("API_BASE_URL", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("uses the configured backend, without a trailing slash", async () => {
    expect(await loadWith({ url: " https://example--waypoint-web.modal.run/ ", nodeEnv: "production" })).toBe(
      "https://example--waypoint-web.modal.run",
    );
  });

  it("falls back to the local backend only in development and tests", async () => {
    expect(await loadWith({ nodeEnv: "development" })).toBe("http://localhost:8000");
    expect(await loadWith({ nodeEnv: "test" })).toBe("http://localhost:8000");
  });

  it("never calls localhost in production: it logs why instead", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await loadWith({ nodeEnv: "production" })).toBe("");
    expect(error).toHaveBeenCalledWith(expect.stringContaining("NEXT_PUBLIC_API_BASE_URL is not set"));
  });
});
