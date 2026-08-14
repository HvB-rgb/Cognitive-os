/** @type {import('next').NextConfig} */
const nextConfig = {
  experimental: {
    /*
     * Client-side Router Cache.
     *
     * Next caches the RSC payload of visited routes in the browser, so
     * returning to a page you were just on renders from memory with no server
     * round trip. Raising the dynamic window makes back-and-forth navigation —
     * dashboard to entries and back, which is most real usage — feel instant.
     *
     * Per-browser and per-session, NOT a shared server cache. That distinction
     * matters: these pages are user-specific and resolved from a cookie, so
     * caching them server-side would serve one user's entries to another.
     * Never add revalidate or force-cache to those routes.
     *
     * Cost is staleness: a new capture may not appear on a cached page for up
     * to 2 minutes. router.refresh() after capture is the escape hatch.
     */
    staleTimes: {
      dynamic: 120,
      static: 300,
    },
  },
};

export default nextConfig;
