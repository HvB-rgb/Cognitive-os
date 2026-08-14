from backend.models.schemas import AIProcessingResult

MAX_BUCKETS = 20


def _best_topical_match(
    entry_topics: list[str],
    bucket_profiles: dict[str, list[str]] | None,
    candidates: list[str],
) -> str | None:
    """
    The existing bucket whose contents overlap most with this entry's topics.

    Ties break toward the bucket with the smaller topic profile — a narrow,
    focused bucket is a more meaningful home than a broad one that overlaps
    with everything.
    """
    if not entry_topics or not bucket_profiles:
        return None

    wanted = set(entry_topics)
    best, best_score, best_breadth = None, 0, 0
    for bucket in candidates:
        topics = bucket_profiles.get(bucket)
        if not topics:
            continue
        score = len(wanted & set(topics))
        if score > best_score or (score == best_score and score > 0 and len(topics) < best_breadth):
            best, best_score, best_breadth = bucket, score, len(topics)

    return best if best_score > 0 else None


def apply_bucket_guardrail(
    result: AIProcessingResult,
    existing_buckets: list[str],
    bucket_profiles: dict[str, list[str]] | None = None,
) -> AIProcessingResult:
    """
    Hard cap on bucket count. If the user is at the limit and the model wants a
    new bucket, the entry is merged into an existing one instead.

    Which one used to be `existing_buckets[0]` — whatever happened to sort or
    insert first, which is arbitrary and silently wrong. Now it merges into the
    bucket whose entries share the most topics with this one, using the facets
    the entry already carries. No extra model call.

    The old behaviour remains the last resort, for entries with no facets (the
    mock path) or when nothing overlaps at all.
    """
    is_new_bucket = result.suggested_bucket not in existing_buckets
    at_limit = len(existing_buckets) >= MAX_BUCKETS

    if not (is_new_bucket and at_limit):
        return result

    entry_topics = (result.facets or {}).get("topics") or []
    fallback = _best_topical_match(entry_topics, bucket_profiles, existing_buckets)

    if fallback:
        print(
            f"[Bucket Logic] Cap reached — merging '{result.suggested_bucket}' into "
            f"'{fallback}' (shared topics: {sorted(set(entry_topics) & set(bucket_profiles.get(fallback, [])))})"
        )
    else:
        fallback = existing_buckets[0] if existing_buckets else "Unsorted"
        print(
            f"[Bucket Logic] Cap reached — no topical match for "
            f"'{result.suggested_bucket}', falling back to '{fallback}'"
        )

    result.suggested_bucket = fallback
    return result
