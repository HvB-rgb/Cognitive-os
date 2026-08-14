"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import styles from "./navprogress.module.css";

/**
 * Thin progress bar across the top during navigation.
 *
 * loading.tsx skeletons only appear once the new route segment starts
 * rendering. Between the tap and that moment there is a gap — the server is
 * still producing the RSC payload — where nothing on screen has changed. On a
 * slow connection that gap is most of the wait, and it is exactly the window
 * where the app feels unresponsive.
 *
 * This fills that gap: the bar appears on the tap itself.
 *
 * Detection works by intercepting clicks on internal links during the capture
 * phase, rather than by watching the router. App Router exposes no
 * "navigation started" event in 14.x, and reacting to pathname changes is
 * useless here because those fire when navigation has already *finished*.
 */
export default function NavProgress() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [active, setActive] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Any completed navigation clears the bar.
  useEffect(() => {
    setActive(false);
    if (timer.current) clearTimeout(timer.current);
  }, [pathname, searchParams]);

  useEffect(() => {
    function onClick(e: MouseEvent) {
      // Let the browser handle anything that isn't a plain left-click
      // navigation — new tabs, downloads, modified clicks.
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
        return;
      }

      const anchor = (e.target as HTMLElement | null)?.closest?.("a");
      if (!anchor) return;

      const href = anchor.getAttribute("href");
      if (!href || !href.startsWith("/")) return;          // external or hash
      if (anchor.getAttribute("target")) return;            // opens elsewhere
      if (anchor.hasAttribute("download")) return;

      // Same page: no navigation will occur, so showing a bar would leave it
      // hanging until something else clears it.
      const current = pathname + (searchParams.toString() ? `?${searchParams}` : "");
      if (href === current) return;

      setActive(true);

      // Safety valve. If a navigation is cancelled or fails there is no
      // pathname change to switch this off, and a bar stuck at 90% forever
      // looks worse than no bar at all.
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setActive(false), 10000);
    }

    // Capture phase so this runs before React's own handlers, and still fires
    // for links rendered anywhere in the tree.
    document.addEventListener("click", onClick, true);
    return () => {
      document.removeEventListener("click", onClick, true);
      if (timer.current) clearTimeout(timer.current);
    };
  }, [pathname, searchParams]);

  if (!active) return null;

  return (
    <div className={styles.track} role="progressbar" aria-label="Loading page">
      <div className={styles.bar} />
    </div>
  );
}
