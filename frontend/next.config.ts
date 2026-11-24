import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // deploy/vps: `next build` also writes .next/standalone, a self-contained server the Docker
  // image copies without node_modules. Harmless for `next dev` and for Vercel-style hosting.
  output: "standalone",
};

export default nextConfig;
