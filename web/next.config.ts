import type { NextConfig } from "next";

const config: NextConfig = {
  poweredByHeader: false,
  // Leave room above the API's 25 MiB limit so it can reject an oversized upload itself.
  experimental: { proxyClientMaxBodySize: 26 * 1024 * 1024 },
  async rewrites() {
    const upstream = process.env.RESEARCH_API_URL || "http://127.0.0.1:8767";
    return [{ source: "/v1/:path*", destination: upstream + "/v1/:path*" }];
  },
};
export default config;
