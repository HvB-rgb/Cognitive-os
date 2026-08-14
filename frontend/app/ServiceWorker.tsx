"use client";

import { useEffect } from "react";

/**
 * Registers the service worker.
 *
 * Its only purpose is installability: Chrome won't offer "Add to Home Screen"
 * — and therefore won't register the app as a share target — unless a service
 * worker with a fetch handler is active. See public/sw.js.
 *
 * Renders nothing. Failures are swallowed deliberately: an unregistered worker
 * costs you the install prompt, not the app, and there is nothing a user could
 * do with the error.
 */
export default function ServiceWorker() {
  useEffect(() => {
    if (typeof window === "undefined" || !("serviceWorker" in navigator)) return;

    // Registering during load contends with the page's own requests, which on
    // a phone is exactly when they're scarcest.
    const onLoad = () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    };

    if (document.readyState === "complete") {
      onLoad();
    } else {
      window.addEventListener("load", onLoad);
      return () => window.removeEventListener("load", onLoad);
    }
  }, []);

  return null;
}
