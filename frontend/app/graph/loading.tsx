import { SkeletonPage } from "@/components/Skeleton";

// Shown instantly on navigation while the server component fetches. Without
// this file Next.js keeps the previous page on screen for the whole round
// trip, so tapping a link appears to do nothing.
export default function Loading() {
  return <SkeletonPage title="Knowledge graph" cards={2} />;
}
