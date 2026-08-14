import { Suspense } from "react";
import type { Metadata, Viewport } from "next";
import "./globals.css";
import ServiceWorker from "./ServiceWorker";
import NavProgress from "@/components/NavProgress";

export const metadata: Metadata = {
  title: "Cognitive OS",
  description: "Your personal knowledge layer",
  manifest: "/manifest.json",
  appleWebApp: {
    // iOS ignores the manifest for standalone mode and reads these instead.
    // It still won't register as a share target — Apple doesn't implement Web
    // Share Target — but the home-screen app itself works.
    capable: true,
    title: "Cognitive",
    statusBarStyle: "black-translucent",
  },
};

export const viewport: Viewport = {
  themeColor: "#0f0f0f",
  // Standalone PWAs sit under the status bar and notch; without this the top
  // of every page is obscured on a phone.
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-surface text-white antialiased">
        {/* useSearchParams needs a boundary, or the whole app opts into
            client rendering and every page loses static optimisation. */}
        <Suspense fallback={null}>
          <NavProgress />
        </Suspense>
        {children}
        <ServiceWorker />
      </body>
    </html>
  );
}
