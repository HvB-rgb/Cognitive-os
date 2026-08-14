"""
Migrate facets written under the old content_form vocabulary.

    python -m backend.scripts.migrate_content_forms --dry-run
    python -m backend.scripts.migrate_content_forms

Two populations, handled differently on purpose:

  analysis / discussion / review  -> opinion
      A pure rename. The old labels were three ways of saying "someone is
      arguing something", collapsed into one. No model call needed — the
      judgement was right, only the name changed.

  news  -> re-extract
      This one was measurably broken. "news = reports an event" became the
      model's default sink for any short declarative sentence: a spot check of
      8 entries found 6 wrong, including a mechanism explanation, a mortality
      statistic and a first-person travel note. There is no safe mechanical
      mapping because the label carries no reliable information — these need a
      genuine second look under the sharpened definitions.

Everything else (tutorial, explainer, reference, personal, promotional, noise)
survives unchanged; those labels did not move.
"""

import argparse
import asyncio
import re
from collections import Counter

from backend.services.facets import LEGACY_FORM_MAP, extract_facets
from backend.services.supabase_client import supabase

# Same pacing as the facet backfill: Groq's free tier caps at 8000 TOKENS per
# minute, and a facet call runs ~1000-1500. Parallelism here is net negative —
# a 429 costs a full call's latency and returns nothing.
SECONDS_BETWEEN_CALLS = 9.0
MAX_RETRIES = 3


async def rename_legacy(dry_run: bool) -> int:
    rows = supabase.table("cognitive_entries").select(
        "id, facets"
    ).not_.is_("facets", "null").execute().data or []

    targets = [
        r for r in rows
        if (r.get("facets") or {}).get("content_form") in LEGACY_FORM_MAP
    ]

    moves = Counter(
        (r["facets"]["content_form"], LEGACY_FORM_MAP[r["facets"]["content_form"]])
        for r in targets
    )
    print(f"rename: {len(targets)} entries")
    for (old, new), n in moves.most_common():
        print(f"    {old:12} -> {new:12} {n}")

    if dry_run or not targets:
        return len(targets)

    done = 0
    for r in targets:
        facets = dict(r["facets"])
        facets["content_form"] = LEGACY_FORM_MAP[facets["content_form"]]
        try:
            supabase.table("cognitive_entries").update(
                {"facets": facets}
            ).eq("id", r["id"]).execute()
            done += 1
        except Exception as e:
            print(f"  rename failed for {r['id']}: {str(e)[:70]}")
    return done


async def reextract_news(dry_run: bool, limit: int | None) -> tuple[int, int]:
    rows = supabase.table("cognitive_entries").select(
        "id, title, cleaned_text, facets"
    ).not_.is_("facets", "null").not_.is_("cleaned_text", "null").execute().data or []

    targets = [r for r in rows if (r.get("facets") or {}).get("content_form") == "news"]
    if limit:
        targets = targets[:limit]

    print(f"re-extract: {len(targets)} entries previously labelled 'news'")
    if dry_run:
        for r in targets[:8]:
            print(f"    {(r.get('title') or '')[:64]}")
        if len(targets) > 8:
            print(f"    … and {len(targets) - 8} more")
        return len(targets), 0

    written = failed = 0
    for i, r in enumerate(targets, 1):
        facets = None
        for attempt in range(MAX_RETRIES):
            facets = await extract_facets(r["cleaned_text"])
            if facets is not None:
                break
            await asyncio.sleep(SECONDS_BETWEEN_CALLS * (attempt + 1))

        if facets is None:
            failed += 1
        else:
            try:
                supabase.table("cognitive_entries").update(
                    {"facets": facets}
                ).eq("id", r["id"]).execute()
                written += 1
            except Exception as e:
                print(f"  write failed for {r['id']}: {str(e)[:70]}")
                failed += 1

        if i % 10 == 0:
            print(f"    {i}/{len(targets)} …")
        await asyncio.sleep(SECONDS_BETWEEN_CALLS)

    return written, failed


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None,
                        help="Cap the re-extraction population (renames are always full).")
    args = parser.parse_args()

    if not supabase:
        print("[Migrate] No database connection")
        return

    renamed = await rename_legacy(args.dry_run)
    print()
    written, failed = await reextract_news(args.dry_run, args.limit)

    print()
    if args.dry_run:
        print("(dry run — nothing written)")
    else:
        print(f"[Migrate] {renamed} renamed, {written} re-extracted, {failed} failed")
        if failed:
            print("[Migrate] Re-run to retry the failures; they keep the old label until then.")


if __name__ == "__main__":
    asyncio.run(main())
