import type { NextConfig } from "next";
const config: NextConfig = {
  // Self-contained server bundle for the container image only. Native `next start`
  // keeps the default output. Note: rewrites below are resolved at BUILD time, so the
  // image receives RELAY_URL as a Docker build argument.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  outputFileTracingRoot: process.cwd(),
  turbopack: { root: process.cwd() },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${process.env.RELAY_URL || "http://127.0.0.1:8080"}/:path*`,
      },
    ];
  },
};
export default config;
