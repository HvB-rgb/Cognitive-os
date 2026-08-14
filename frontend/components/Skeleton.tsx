import styles from "./skeleton.module.css";

/**
 * Placeholder shown while a server component fetches.
 *
 * Every page here is `force-dynamic`, so navigation waits on a Supabase round
 * trip before React renders anything. Without a loading.tsx, Next.js holds the
 * OLD page on screen for that whole time — the tap appears to do nothing, then
 * the screen changes abruptly. That reads as a broken app rather than a slow
 * one, which is why this exists before any of the actual query optimisation.
 *
 * Shapes roughly match the real layout so the transition doesn't jump.
 */
export function SkeletonLine({ w = "100%" }: { w?: string }) {
  return <div className={styles.line} style={{ width: w }} />;
}

export function SkeletonCard() {
  return (
    <div className={styles.card}>
      <SkeletonLine w="55%" />
      <SkeletonLine w="90%" />
      <SkeletonLine w="35%" />
    </div>
  );
}

export function SkeletonPage({
  title,
  cards = 4,
}: {
  title?: string;
  cards?: number;
}) {
  return (
    <div className={styles.wrap}>
      {title ? (
        <h1 className={styles.title}>{title}</h1>
      ) : (
        <SkeletonLine w="180px" />
      )}
      <div className={styles.stack}>
        {Array.from({ length: cards }).map((_, i) => (
          <SkeletonCard key={i} />
        ))}
      </div>
    </div>
  );
}
