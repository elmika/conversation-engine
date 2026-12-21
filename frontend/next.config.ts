import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // ESLint runs as its own step (`pnpm lint`, `make lint`, CI); Next 15 would lint again in the build.
  eslint: { ignoreDuringBuilds: true },
};

export default nextConfig;
