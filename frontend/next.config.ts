import type { NextConfig } from "next";

// Local development only: Next forwards /api to the FastAPI dev server. On Vercel the
// root vercel.json routes /api/* to the backend service before requests reach Next.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://127.0.0.1:8010";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // The browser always calls relative /api paths on the same origin.
  rewrites() {
    if (process.env.VERCEL) return [];
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
};

export default nextConfig;
