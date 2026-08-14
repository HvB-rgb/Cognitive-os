"""
Derive and store roles for existing entries.

    python -m backend.scripts.backfill_roles --dry-run
    python -m backend.scripts.backfill_roles

Pure local computation — derive_role does no I/O and makes no model call, so
this costs nothing but the writes. Run it once after migration 010; from then
on ingest sets the role directly and a persona edit triggers a recompute.

Entries with no facets are skipped rather than written as NULL: they may be
awaiting the facet backfill, and a NULL role would make them look deliberately
unclassifiable rather than merely unprocessed.

A NULL role on an entry that DOES have facets is a real answer — derive_role
abstains when the user has no persona, because guessing would hand the chef the
lawyer's answer with false confidence.
"""

import argparse
import asyncio
from collections import Counter

from backend.services.profile import derive_role, get_profile
from backend.services.supabase_client import supabase


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not supabase:
        print("[Roles] No database connection")
        return

    rows = supabase.table("cognitive_entries").select(
        "id, user_id, title, facets, role"
    ).execute().data or []

    by_user: dict[str, list[dict]] = {}
    for r in rows:
        by_user.setdefault(r["user_id"], []).append(r)

    totals: Counter = Counter()
    no_facets = 0
    planned: list[tuple[str, dict]] = []

    for user_id, entries in by_user.items():
        profile = await get_profile(user_id)
        for e in entries:
            if not e.get("facets"):
                no_facets += 1
                continue
            derived = derive_role(e["facets"], profile)
            totals[derived["role"]] += 1
            planned.append((e["id"], derived))

    print(f"{len(planned)} entries to write, {no_facets} skipped (no facets)")
    print()
    print("role distribution:")
    for role, n in totals.most_common():
        label = str(role) if role is not None else "None (no persona set)"
        print(f"  {label:26} {n:4}")

    if args.dry_run:
        print("\n(dry run — nothing written)")
        return

    print()
    written = 0
    for entry_id, derived in planned:
        try:
            supabase.table("cognitive_entries").update({
                "role": derived["role"],
                "role_reason": derived["reason"],
                "role_confidence": derived["confidence"],
            }).eq("id", entry_id).execute()
            written += 1
        except Exception as e:
            print(f"[Roles] Failed {entry_id}: {str(e)[:80]}")

    print(f"[Roles] Wrote {written}/{len(planned)}")
    if totals.get(None):
        print(f"[Roles] {totals[None]} abstained — those users have no persona yet. "
              f"Setting one triggers an automatic recompute.")


if __name__ == "__main__":
    asyncio.run(main())
