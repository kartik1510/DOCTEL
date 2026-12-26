/** Next.js configuration for DocIntel web.
 *  Implements MTS §2.5 (deployment), §6 (engineering rules).
 *  @type {import('next').NextConfig}
 */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Mounted at the root of its own dedicated host port (3080) instead
  // of behind the `/doctel/` reverse proxy. `basePath` and `assetPrefix`
  // are intentionally empty — setting them to `/doctel` would rewrite
  // every internal href so the browser fetches `/doctel/_next/...` which
  // 404s on a standalone port and renders the page as raw unstyled HTML.
  // (Sprint 17+: switched deployment to direct host-port binding.)
  basePath: "",
  assetPrefix: "",
  // Required so the production Dockerfile can ship a self-contained
  // `.next/standalone/` tree (a pruned server bundle + only the deps
  // Next.js detected at build time). Without this the runtime stage has
  // no way to start the server — the public `pnpm dev` flow uses
  // `next dev` instead and doesn't need it.
  output: "standalone",
  experimental: {
    // typedRoutes disabled in Sprint 6 — generated .next/types/routes.d.ts
    // doesn't keep up with route groups, and admin pages use hard-coded href
    // strings anyway. Enable once the route surface stabilises.
    typedRoutes: false,
    // Disable Next 14's prerender pass for the legacy /pages-router
    // 404 / 500 fallback pages; the app-router root layout already
    // opts all routes into dynamic rendering, but the pages-router
    // fallback pages re-trigger a build-time `useContext()` chain that
    // has no Provider and crashes the build. Tracked as Sprint 13
    // cleanup; removing this flag once error.tsx is converted to a
    // server component.
    prerenderEarlyExit: false,
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Strict-Transport-Security",
            value: "max-age=63072000; includeSubDomains; preload",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
        ],
      },
    ];
  },
  // Proxy API requests server-side so the browser always talks to the same
  // origin as the web app. This is critical for cookie-based auth: a
  // cross-origin XHR with `credentials: "include"` requires `SameSite=None`
  // + `Secure` cookies, which can only be served over HTTPS. By proxying
  // `/v1/*` and `/api/*` from the web origin to the API container, the
  // browser sees a same-origin request and HttpOnly cookies just work.
  async rewrites() {
    const apiTarget =
      process.env.NEXT_API_REWRITE_TARGET ||
      process.env.NEXT_PUBLIC_API_URL_INTERNAL ||
      "http://docintel-api:8000";
    return [
      { source: "/v1/:path*", destination: `${apiTarget}/v1/:path*` },
      { source: "/api/:path*", destination: `${apiTarget}/:path*` },
      { source: "/openapi.json", destination: `${apiTarget}/openapi.json` },
      { source: "/docs", destination: `${apiTarget}/docs` },
      { source: "/healthz", destination: `${apiTarget}/healthz` },
    ];
  },
};

export default nextConfig;
