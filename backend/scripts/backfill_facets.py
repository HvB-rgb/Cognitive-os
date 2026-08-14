"""
Backfill objective facets for entries written before migration 008.

    python -m backend.scripts.backfill_facets --help
    python -m backend.scripts.backfill_facets --limit 10
    python -m backend.scripts.backfill_facets

Resumable by construction: it selects rows where `facets IS NULL`, so
interrupting and re-running simply continues. Nothing is overwritten and no
existing column is touched — this only fills in the new one.

Facets are what profile.derive_role() reads, so until this has run over the
corpus, role derivation abstains on every historical entry.

Embedding backfill used to live here too and was removed along with
services/embeddings.py. When embeddings are rebuilt, add a second phase that
selects on `embedding IS NULL` and embeds facets.embedding_text(...) — using
that same helper matters, so backfilled vectors land in the same space as ones
written at ingest.
"""

import argparse
import asyncio
import re

from backend.services.facets import extract_facets
from backend.services.supabase_client import supabase

# Groq's free tier caps at 8000 TOKENS per minute, not requests. A facet call
# runs ~1000-1500 tokens, so the real ceiling is ~5-7 calls/min. Concurrency 4
# blew straight through it and most of the run came back 429.
#
# Serial, with a pause sized to the token budget. Slower, but a 429 costs a
# whole call's latency for nothing, so parallelism here was net negative.
FACET_CONCURRENCY = 1
SECONDS_BETWEEN_CALLS = 9.0

MAX_RETRIES = 3


async def _fetch_pending(batch_size: int, skip_ids: set[str]) -> list[dict]:
    """
    Rows still missing facets. Requires cleaned_text — an entry with no text has
    nothing to extract from and would fail on every run forever.

    skip_ids excludes rows already attempted in THIS run. Without it, failures
    stay NULL and the next fetch returns the same rows, so the loop churns:
    the previous run scanned 439 rows to write 194.
    """
    try:
        query = (
            supabase.table("cognitive_entries")
            .select("id, cleaned_text")
            .is_("facets", "null")
            .not_.is_("cleaned_text", "null")
        )
        # Over-fetch, then filter locally — PostgREST's not-in gets unwieldy
        # once skip_ids grows past a few dozen.
        result = query.limit(batch_size + len(skip_ids)).execute()
        rows = [r for r in (result.data or []) if r["id"] not in skip_ids]
        return rows[:batch_size]
    except Exception as e:
        print(f"[Backfill] Fetch failed: {e}")
        return []


def _retry_after(err: Exception) -> float | None:
    """Groq's 429 body states how long to wait — honour it rather than guessing."""
    m = re.search(r"try again in ([\d.]+)s", str(err))
    return float(m.group(1)) if m else None


async def _extract_one(entry: dict, sem: asyncio.Semaphore) -> tuple[str, dict | None]:
    """
    One entry, with backoff on rate limits.

    extract_facets swallows its own exceptions and returns None, so a 429 is
    indistinguishable from a real failure here. We retry a fixed number of
    times with the pause Groq asks for; a row that still fails is left NULL for
    a later run rather than written with placeholder facets.
    """
    async with sem:
        for attempt in range(MAX_RETRIES):
            facets = await extract_facets(entry["cleaned_text"])
            if facets is not None:
                await asyncio.sleep(SECONDS_BETWEEN_CALLS)
                return entry["id"], facets
            # Backoff grows because we can't see the error here — the first
            # retry covers a transient 429, later ones a longer stall.
            await asyncio.sleep(SECONDS_BETWEEN_CALLS * (attempt + 1))
        return entry["id"], None


async def backfill_facets(batch_size: int, limit: int | None) -> tuple[int, int]:
    """Returns (written, failed)."""
    attempted: set[str] = set()
    written_total = 0
    failed_total = 0

    while limit is None or len(attempted) < limit:
        size = batch_size if limit is None else min(batch_size, limit - len(attempted))
        entries = await _fetch_pending(size, attempted)
        if not entries:
            break

        sem = asyncio.Semaphore(FACET_CONCURRENCY)
        results = await asyncio.gather(*(_extract_one(e, sem) for e in entries))

        written = 0
        for entry_id, facets in results:
            attempted.add(entry_id)
            if facets is None:
                # Left NULL deliberately so a later run retries it. Writing a
                # placeholder would make the row permanently invisible to this
                # query while looking like it had been processed.
                failed_total += 1
                continue
            try:
                supabase.table("cognitive_entries").update(
                    {"facets": facets}
                ).eq("id", entry_id).execute()
                written += 1
            except Exception as e:
                print(f"[Backfill] Write failed for {entry_id}: {e}")
                failed_total += 1

        written_total += written
        print(f"[Backfill] {written}/{len(entries)} written, {len(attempted)} attempted")

        if len(entries) < size:
            break

    return written_total, failed_total


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--limit", type=int, default=None,
                        help="Stop after N entries. Omit to process all.")
    args = parser.parse_args()

    if not supabase:
        print("[Backfill] No database connection — check SUPABASE_URL / SUPABASE_KEY")
        return

    written, failed = await backfill_facets(args.batch_size, args.limit)
    print(f"[Backfill] Complete — {written} written, {failed} still missing facets")
    if failed:
        print("[Backfill] Re-run to retry the failures; they were left NULL on purpose.")


if __name__ == "__main__":
    asyncio.run(main())
