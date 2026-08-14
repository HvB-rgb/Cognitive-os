"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import styles from "./persona.module.css";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "";

type Profile = {
  profession: string | null;
  professional_domains: string[];
  aspiration: string | null;
  aspiration_domains: string[];
  learning_goals: string[];
  interests: string[];
  is_configured: boolean;
};

type Inferred = {
  professional_domains: string[];
  aspiration_domains: string[];
  interests: string[];
};

const GROUPS = [
  ["professional_domains", "Your field", "Instructional content here counts as learning"],
  ["aspiration_domains", "Where you're heading", "What you're working toward"],
  ["interests", "For enjoyment", "Followed, but not work"],
] as const;

export default function PersonaPage() {
  const router = useRouter();
  const [stage, setStage] = useState<"loading" | "edit" | "confirm" | "saved">("loading");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [form, setForm] = useState({
    profession: "",
    aspiration: "",
    learningGoals: "",
    interests: "",
  });
  const [inferred, setInferred] = useState<Inferred>({
    professional_domains: [],
    aspiration_domains: [],
    interests: [],
  });

  function authHeaders() {
    return {
      "Content-Type": "application/json",
      "X-Dashboard-Token": localStorage.getItem("dashboard_token") ?? "",
    };
  }

  const splitList = (v: string) =>
    v.split(",").map((s) => s.trim()).filter(Boolean);

  useEffect(() => {
    fetch(`${BACKEND_URL}/api/dashboard/profile`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((p: Profile) => {
        setForm({
          profession: p.profession ?? "",
          aspiration: p.aspiration ?? "",
          learningGoals: (p.learning_goals ?? []).join(", "),
          interests: "",
        });
        setInferred({
          professional_domains: p.professional_domains ?? [],
          aspiration_domains: p.aspiration_domains ?? [],
          interests: p.interests ?? [],
        });
        setStage("edit");
      })
      .catch(() => setStage("edit"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleInfer(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/dashboard/profile/infer`, {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          profession: form.profession || null,
          aspiration: form.aspiration || null,
          learning_goals: splitList(form.learningGoals),
          interests_text: form.interests || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail ?? "Couldn't read that.");
        return;
      }
      // Merge rather than replace: anything already confirmed shouldn't
      // silently vanish because a re-inference didn't happen to suggest it.
      setInferred((prev) => ({
        professional_domains: Array.from(
          new Set([...prev.professional_domains, ...(data.professional_domains ?? [])])
        ),
        aspiration_domains: Array.from(
          new Set([...prev.aspiration_domains, ...(data.aspiration_domains ?? [])])
        ),
        interests: Array.from(new Set([...prev.interests, ...(data.interests ?? [])])),
      }));
      setStage("confirm");
    } catch {
      setError("Couldn't reach the server.");
    } finally {
      setBusy(false);
    }
  }

  function toggle(group: keyof Inferred, topic: string) {
    setInferred((prev) => ({
      ...prev,
      [group]: prev[group].filter((t) => t !== topic),
    }));
  }

  async function handleSave() {
    setError(null);
    setBusy(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/dashboard/profile`, {
        method: "PATCH",
        headers: authHeaders(),
        body: JSON.stringify({
          profession: form.profession || null,
          aspiration: form.aspiration || null,
          learning_goals: splitList(form.learningGoals),
          professional_domains: inferred.professional_domains,
          aspiration_domains: inferred.aspiration_domains,
          interests: inferred.interests,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setError(data.detail ?? "Couldn't save.");
        return;
      }
      setStage("saved");
    } catch {
      setError("Couldn't reach the server.");
    } finally {
      setBusy(false);
    }
  }

  if (stage === "loading") {
    return (
      <main className={styles.wrap}>
        <div className={styles.spinner} aria-hidden />
      </main>
    );
  }

  if (stage === "saved") {
    return (
      <main className={styles.wrap}>
        <div className={styles.tick} aria-hidden>✓</div>
        <h1 className={styles.h1}>Saved</h1>
        <p className={styles.sub}>
          Everything you&apos;ve captured has been re-sorted against this. Nothing was
          re-processed — the same entries just mean something different now.
        </p>
        <div className={styles.actions}>
          <Link href="/entries" className={styles.primary}>See your entries</Link>
          <Link href="/dashboard" className={styles.secondary}>Dashboard</Link>
        </div>
      </main>
    );
  }

  return (
    <main className={styles.wrap}>
      <Link href="/dashboard" className={styles.back}>← Dashboard</Link>

      {stage === "edit" && (
        <form onSubmit={handleInfer} className={styles.form}>
          <h1 className={styles.h1}>About you</h1>
          <p className={styles.sub}>
            This decides how what you save gets sorted. The same cooking video is
            study for a chef and downtime for a lawyer — without this, we don&apos;t
            guess either way.
          </p>

          <label className={styles.label}>
            What do you do right now?
            <input
              className={styles.input}
              value={form.profession}
              onChange={(e) => setForm({ ...form, profession: e.target.value })}
              placeholder="e.g. corporate lawyer"
            />
          </label>

          <label className={styles.label}>
            What do you want to become?
            <input
              className={styles.input}
              value={form.aspiration}
              onChange={(e) => setForm({ ...form, aspiration: e.target.value })}
              placeholder="e.g. restaurant owner"
            />
          </label>

          <label className={styles.label}>
            What are you trying to learn?
            <input
              className={styles.input}
              value={form.learningGoals}
              onChange={(e) => setForm({ ...form, learningGoals: e.target.value })}
              placeholder="e.g. pastry, cost control"
            />
          </label>

          <label className={styles.label}>
            What do you follow just for enjoyment?
            <input
              className={styles.input}
              value={form.interests}
              onChange={(e) => setForm({ ...form, interests: e.target.value })}
              placeholder="e.g. football, film"
            />
          </label>

          {error && <p className={styles.err}>{error}</p>}

          <button className={styles.primary} type="submit" disabled={busy}>
            {busy ? "Reading…" : "Continue"}
          </button>
        </form>
      )}

      {stage === "confirm" && (
        <div className={styles.form}>
          <h1 className={styles.h1}>Does this look right?</h1>
          <p className={styles.sub}>
            Tap anything that doesn&apos;t fit to remove it. What stays here decides
            whether something counts as work or leisure for you.
          </p>

          {GROUPS.map(([key, label, hint]) =>
            inferred[key].length > 0 ? (
              <div key={key} className={styles.group}>
                <p className={styles.groupLabel}>{label}</p>
                <p className={styles.groupHint}>{hint}</p>
                <div className={styles.chips}>
                  {inferred[key].map((topic) => (
                    <button
                      key={topic}
                      type="button"
                      className={styles.chip}
                      onClick={() => toggle(key, topic)}
                    >
                      {topic} ×
                    </button>
                  ))}
                </div>
              </div>
            ) : null
          )}

          {inferred.professional_domains.length === 0 &&
            inferred.aspiration_domains.length === 0 &&
            inferred.interests.length === 0 && (
              <p className={styles.sub}>
                Nothing matched our topic list. Saving now leaves sorting off —
                entries still get categorised, just without the work-vs-leisure split.
              </p>
            )}

          {error && <p className={styles.err}>{error}</p>}

          <div className={styles.actions}>
            <button className={styles.primary} onClick={handleSave} disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
            <button
              className={styles.secondary}
              onClick={() => setStage("edit")}
              disabled={busy}
            >
              Back
            </button>
          </div>
        </div>
      )}
    </main>
  );
}
