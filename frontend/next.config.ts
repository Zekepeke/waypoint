import path from "node:path";
import { loadEnvConfig } from "@next/env";
import type { NextConfig } from "next";

// The repo keeps a single .env at the root; load it so NEXT_PUBLIC_* vars reach the frontend.
loadEnvConfig(path.resolve(process.cwd(), ".."), true, console, true);

const nextConfig: NextConfig = {
  async redirects() {
    return [
      {
        source: "/tripPlanning",
        destination: "/trip-planning",
        permanent: true,
      },
      {
        source: "/TripPlanning",
        destination: "/trip-planning",
        permanent: true,
      },
    ];
  },
};

export default nextConfig;
