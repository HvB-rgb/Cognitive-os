"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import styles from "./share.module.css";

type State =
  | { kind: "saving" }
  | { kind: "saved"; title: string | null; bucket: string | null }
  | { kind: "error"; message: string; needsAuth?: boolean };

function ShareHandler() {
  const params = useSearchParams();
  const router = useRouter();
  const [state, setState] = useState<State>({ kind: "saving" });

  // React 18 StrictMode mounts effects twice in development. Without this the
  // same share is captured as two entries — invisible in dev, and a real
  // duplicate if it ever ships that way.
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const payload = {
      title: params.get("title") ?? undefined,
      text: params.get("text") ?? undefined,
      url: params.get("url") ?? undefined,
    };

    if (!payload.title && !payload.text && !payload.url) {
      setState({ kind: "error", message: "Nothing was shared." });
      return;
    }

    fetch("/api/share", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          setState({
            kind: "error",
            message: data.error ?? "Couldn't save that.",
            needsAuth: data.needsAuth,
          });
          return;
        }
        setState({ kind: "saved", title: data.title, bucket: data.bucket });
      })
      .catch(() =>
        setState({ kind: "error", message: "Couldn't reach the server." })
      );
  }, [params]);

  return (
    <main className={styles.wrap}>
      {state.kind === "saving" && (
        <>
          <div className={styles.spinner} aria-hidden />
          <h1 className={styles.h1}>Saving…</h1>
          <p className={styles.sub}>Reading and filing this for you.</p>
        </>
      )}

      {state.kind === "saved" && (
        <>
          <div className={styles.tick} aria-hidden>✓</div>
          <h1 className={styles.h1}>Saved</h1>
          {state.title && <p className={styles.title}>{state.title}</p>}
          {state.bucket && <p className={styles.bucket}>📁 {state.bucket}</p>}
          <div className={styles.actions}>
            <button className={styles.primary} onClick={() => window.close()}>
              Done
            </button>
            <button
              className={styles.secondary}
              onClick={() => router.push("/dashboard")}
            >
              Open Cognitive
            </button>
          </div>
          <p className={styles.hint}>
            Wrong category? Fix it from the dashboard — it learns from that.
          </p>
        </>
      )}

      {state.kind === "error" && (
        <>
          <div className={styles.cross} aria-hidden>!</div>
          <h1 className={styles.h1}>
            {state.needsAuth ? "Sign in first" : "Couldn't save"}
          </h1>
          <p className={styles.sub}>
            {state.needsAuth
              ? "Sign in once and sharing will work from then on."
              : state.message}
          </p>
          <div className={styles.actions}>
            <button
              className={styles.primary}
              onClick={() => router.push(state.needsAuth ? "/login" : "/dashboard")}
            >
              {state.needsAuth ? "Sign in" : "Open Cognitive"}
            </button>
          </div>
        </>
      )}
    </main>
  );
}

export default function SharePage() {
  // useSearchParams needs a Suspense boundary, or the whole route opts into
  // client-side rendering and the build warns.
  return (
    <Suspense
      fallback={
        <main className={styles.wrap}>
          <div className={styles.spinner} aria-hidden />
        </main>
      }
    >
      <ShareHandler />
    </Suspense>
  );
}
