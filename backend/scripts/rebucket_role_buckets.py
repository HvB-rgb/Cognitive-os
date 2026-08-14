"""
Re-file entries stranded in role buckets, using facets already on disk.

    python -m backend.scripts.rebucket_role_buckets --dry-run
    python -m backend.scripts.rebucket_role_buckets

ROLE_BUCKETS ("Learning", "Entertainment", "Ideas", "Reflect", "General", ...)
are filtered out of what the classifier is offered, so they can never receive
another entry. That left everything already in them frozen — measured at 68 of
194 faceted entries, 35% of the corpus, holding no subject information at all.
`Learning`'s single biggest topic was `technology`, which already had its own
bucket, so the two had been splitting identical content arbitrarily.

Costs nothing to fix: facets.topics is already stored on every entry, so this
is a pure local computation. No model call.

Placement reuses the same rule as the live guardrail — prefer an existing
bucket that already holds one of the entry's topics, otherwise name a new one
after the topic. Entries with no topics are left exactly as they are; there is
nothing to decide on and guessing would be worse than leaving them.
"""

import argparse
import asyncio
from collections import Counter

from backend.services.ai_engine import ROLE_BUCKETS, _existing_bucket_holding
from backend.services.supabase_client import supabase


def _new_bucket_name(topic: str) -> str:
    return topic.replace("-", " ").title()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the plan and change nothing.")
    args = parser.parse_args()

    if not supabase:
        print("[Rebucket] No database connection")
        return

    rows = supabase.table("cognitive_entries").select(
        "id, user_id, bucket, title, facets"
    ).not_.is_("facets", "null").execute().data or []

    # Per-user, because buckets are per-user and one person's Technology bucket
    # says nothing about another's.
    by_user: dict[str, list[dict]] = {}
    for r in rows:
        by_user.setdefault(r["user_id"], []).append(r)

    planned: list[tuple[str, str, str, str]] = []   # id, user, old, new
    skipped = 0

    for user_id, entries in by_user.items():
        # Topic profile of this user's real (non-role) buckets.
        profiles: dict[str, Counter] = {}
        for e in entries:
            b = e.get("bucket")
            if not b or b in ROLE_BUCKETS:
                continue
            profiles.setdefault(b, Counter()).update((e.get("facets") or {}).get("topics") or [])
        bucket_profiles = {b: [t for t, _ in c.most_common(3)] for b, c in profiles.items() if c}
        candidates = list(bucket_profiles)

        for e in entries:
            if e.get("bucket") not in ROLE_BUCKETS:
                continue
            topics = (e.get("facets") or {}).get("topics") or []
            if not topics:
                skipped += 1
                continue
            target = _existing_bucket_holding(topics, bucket_profiles, candidates)
            if not target:
                target = _new_bucket_name(topics[0])
                # Make it visible to later entries in the same run, so five
                # education notes converge on one bucket instead of five.
                bucket_profiles[target] = topics[:3]
                candidates.append(target)
            planned.append((e["id"], user_id, e["bucket"], target))

    print(f"{len(planned)} entries to re-file, {skipped} skipped (no topics)")
    print()
    moves = Counter((old, new) for _, _, old, new in planned)
    for (old, new), n in moves.most_common():
        print(f"  {old:14} -> {new:16} {n}")

    if args.dry_run:
        print("\n(dry run — nothing written)")
        return

    print()
    ok = 0
    for entry_id, user_id, _old, new in planned:
        try:
            # Bucket row must exist before the entry points at it — the
            # per-user FK added in migration 006 rejects the update otherwise.
            existing = supabase.table("buckets").select("id").eq(
                "user_id", user_id).eq("name", new).execute()
            if not existing.data:
                supabase.table("buckets").insert(
                    {"user_id": user_id, "name": new, "entry_count": 0}).execute()

            supabase.table("cognitive_entries").update(
                {"bucket": new}).eq("id", entry_id).execute()
            ok += 1
        except Exception as e:
            print(f"[Rebucket] Failed {entry_id}: {str(e)[:90]}")

    # Recount from the entries themselves rather than incrementing — the old
    # counts are stale after a bulk move and incrementing would compound it.
    for user_id, entries in by_user.items():
        counts = Counter()
        fresh = supabase.table("cognitive_entries").select("bucket").eq(
            "user_id", user_id).execute().data or []
        for r in fresh:
            if r.get("bucket"):
                counts[r["bucket"]] += 1
        for name, n in counts.items():
            try:
                supabase.table("buckets").update({"entry_count": n}).eq(
                    "user_id", user_id).eq("name", name).execute()
            except Exception:
                pass

    print(f"[Rebucket] Re-filed {ok}/{len(planned)} entries; bucket counts recomputed")


if __name__ == "__main__":
    asyncio.run(main())
