from __future__ import annotations
from backend.services.supabase_client import supabase
import uuid
import hashlib

async def get_or_create_dashboard_token(internal_user_id: str) -> str | None:
    """Returns the user's dashboard token, generating one if it's missing."""
    if not supabase:
        return None
    try:
        result = (
            supabase.table("users")
            .select("dashboard_token")
            .eq("id", internal_user_id)
            .execute()
        )
        if result.data and result.data[0].get("dashboard_token"):
            return result.data[0]["dashboard_token"]

        new_token = str(uuid.uuid4())
        supabase.table("users").update({"dashboard_token": new_token}).eq("id", internal_user_id).execute()
        return new_token
    except Exception as e:
        print(f"[DB] get_or_create_dashboard_token failed: {e}")
        return None


async def reset_dashboard_token(internal_user_id: str) -> str | None:
    """Generates a brand-new token, invalidating the old one immediately."""
    if not supabase:
        return None
    try:
        new_token = str(uuid.uuid4())
        supabase.table("users").update({"dashboard_token": new_token}).eq("id", internal_user_id).execute()
        return new_token
    except Exception as e:
        print(f"[DB] reset_dashboard_token failed: {e}")
        return None

async def get_or_create_user(telegram_id: str) -> dict | None:
    """
    Finds user by telegram_id stored in phone_number field.
    Creates them if they don't exist.
    """
    if not supabase:
        return None
    try:
        result = (
            supabase.table("users")
            .select("*")
            .eq("phone_number", telegram_id)
            .execute()
        )
        if result.data:
            return result.data[0]

        # Create new user
        insert = (
            supabase.table("users")
            .insert({"phone_number": telegram_id})
            .execute()
        )
        return insert.data[0] if insert.data else None
    except Exception as e:
        print(f"[DB] get_or_create_user failed: {e}")
        return None


async def resolve_user(user_id_or_telegram_id: str) -> dict | None:
    """
    Ingestion endpoints are shared between the Telegram bot (sends a
    numeric telegram_id, looked up/created via phone_number) and the web
    frontend (sends an existing internal UUID from login — must never be
    treated as a phone_number, or it'd insert a broken duplicate user).
    """
    if not supabase:
        return None
    try:
        uuid.UUID(user_id_or_telegram_id)
        is_internal_id = True
    except ValueError:
        is_internal_id = False

    if is_internal_id:
        try:
            result = supabase.table("users").select("*").eq("id", user_id_or_telegram_id).execute()
            return result.data[0] if result.data else None
        except Exception as e:
            print(f"[DB] resolve_user (by id) failed: {e}")
            return None

    return await get_or_create_user(user_id_or_telegram_id)


async def get_user_buckets(user_id: str) -> list[str]:
    """
    Returns list of bucket names for this user.
    Used by ai_engine to suggest correct bucket.
    """
    if not supabase:
        return []
    try:
        result = (
            supabase.table("buckets")
            .select("name")
            .eq("user_id", user_id)
            .execute()
        )
        return [row["name"] for row in result.data] if result.data else []
    except Exception as e:
        print(f"[DB] get_user_buckets failed: {e}")
        return []


async def get_bucket_topic_profiles(user_id: str, top_n: int = 3) -> dict[str, list[str]]:
    """
    What each of this user's buckets actually contains, as topic lists.

    Exists because stripping the 16 hardcoded bucket definitions from the
    prompt left buckets with no definition at all. The model saw the bare word
    "Lifestyle" and had to guess what this user meant by it, so it became a
    catch-all — a test run put an education note and an Ayurvedic health
    routine there.

    Describing a bucket by what's already in it keeps the taxonomy the user's
    own rather than one we impose, which was the whole point of removing the
    definitions. Costs nothing extra to produce: facets.topics is already
    stored on every entry.

    Returns e.g. {"Health": ["fitness", "nutrition", "sleep"], ...}.
    Buckets with no faceted entries yet are omitted rather than sent empty.
    """
    if not supabase:
        return {}
    try:
        result = (
            supabase.table("cognitive_entries")
            .select("bucket, facets")
            .eq("user_id", user_id)
            .not_.is_("facets", "null")
            .execute()
        )
    except Exception as e:
        print(f"[DB] get_bucket_topic_profiles failed: {e}")
        return {}

    from collections import Counter
    per_bucket: dict[str, Counter] = {}
    for row in result.data or []:
        bucket = row.get("bucket")
        if not bucket:
            continue
        topics = (row.get("facets") or {}).get("topics") or []
        per_bucket.setdefault(bucket, Counter()).update(topics)

    return {
        bucket: [t for t, _ in counter.most_common(top_n)]
        for bucket, counter in per_bucket.items()
        if counter
    }


async def correct_entry_bucket(
    user_id: str,
    entry_id: str,
    new_bucket: str,
    source: str = "api",
) -> dict | None:
    """
    Move an entry to a different bucket and record that a human said so.

    Returns {"from": old, "to": new, "title": ...} or None if the entry isn't
    this user's. Ownership is checked by filtering on user_id rather than
    trusting the caller — an entry id alone must not be enough to move someone
    else's data.

    The logged correction is the only signal in the system that isn't
    model-generated. Failing to log it does NOT fail the move: the user's
    intent is the entry going where they put it, and losing an audit row is
    a much smaller harm than refusing the edit.
    """
    if not supabase:
        return None

    new_bucket = (new_bucket or "").strip()
    if not new_bucket:
        return None

    try:
        found = (
            supabase.table("cognitive_entries")
            .select("id, bucket, title, facets")
            .eq("id", entry_id)
            .eq("user_id", user_id)
            .execute()
        )
        if not found.data:
            return None
        entry = found.data[0]

        if entry.get("bucket") == new_bucket:
            return {"from": entry.get("bucket"), "to": new_bucket,
                    "title": entry.get("title"), "unchanged": True}

        await get_or_create_bucket(user_id, new_bucket)

        supabase.table("cognitive_entries").update(
            {"bucket": new_bucket}
        ).eq("id", entry_id).eq("user_id", user_id).execute()

        try:
            supabase.table("bucket_corrections").insert({
                "user_id": user_id,
                "entry_id": entry_id,
                "from_bucket": entry.get("bucket"),
                "to_bucket": new_bucket,
                "topics": (entry.get("facets") or {}).get("topics") or [],
                "source": source,
            }).execute()
        except Exception as e:
            print(f"[DB] correction logged failed (move still applied): {e}")

        return {"from": entry.get("bucket"), "to": new_bucket,
                "title": entry.get("title"), "unchanged": False}

    except Exception as e:
        print(f"[DB] correct_entry_bucket failed: {e}")
        return None


async def get_recent_entries(user_id: str, limit: int = 5) -> list[dict]:
    """Most recent entries, newest first. Used by the correction commands so a
    user can say 'the last one was wrong' without knowing any ids."""
    if not supabase:
        return []
    try:
        result = (
            supabase.table("cognitive_entries")
            .select("id, title, bucket, created_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return result.data or []
    except Exception as e:
        print(f"[DB] get_recent_entries failed: {e}")
        return []


async def get_or_create_bucket(user_id: str, bucket_name: str) -> bool:
    """
    Creates bucket if it doesn't exist for this user.
    Returns True on success.
    """
    if not supabase:
        return False
    try:
        existing = (
            supabase.table("buckets")
            .select("id")
            .eq("user_id", user_id)
            .eq("name", bucket_name)
            .execute()
        )
        if existing.data:
            return True

        supabase.table("buckets").insert({
            "user_id": user_id,
            "name": bucket_name,
            "entry_count": 0,
        }).execute()
        return True
    except Exception as e:
        print(f"[DB] get_or_create_bucket failed: {e}")
        return False


async def increment_bucket_count(user_id: str, bucket_name: str):
    """Increments entry_count on the bucket after saving an entry."""
    if not supabase:
        return
    try:
        result = (
            supabase.table("buckets")
            .select("entry_count")
            .eq("user_id", user_id)
            .eq("name", bucket_name)
            .execute()
        )
        if result.data:
            current = result.data[0]["entry_count"] or 0
            supabase.table("buckets").update(
                {"entry_count": current + 1}
            ).eq("user_id", user_id).eq("name", bucket_name).execute()
    except Exception as e:
        print(f"[DB] increment_bucket_count failed: {e}")


async def get_all_users() -> list[dict]:
    """Returns all registered users — used by the weekly digest job."""
    if not supabase:
        return []
    try:
        result = supabase.table("users").select("id, phone_number").execute()
        return result.data if result.data else []
    except Exception as e:
        print(f"[DB] get_all_users failed: {e}")
        return []

# ── Dashboard token management ────────────────────────────────────────────────

async def get_or_create_dashboard_token(internal_user_id: str) -> str | None:
    """Returns the user's dashboard token, generating one if it's missing."""
    if not supabase:
        return None
    try:
        result = (
            supabase.table("users")
            .select("dashboard_token")
            .eq("id", internal_user_id)
            .execute()
        )
        if result.data and result.data[0].get("dashboard_token"):
            return result.data[0]["dashboard_token"]

        new_token = str(uuid.uuid4())
        supabase.table("users").update({"dashboard_token": new_token}).eq("id", internal_user_id).execute()
        return new_token
    except Exception as e:
        print(f"[DB] get_or_create_dashboard_token failed: {e}")
        return None


async def reset_dashboard_token(internal_user_id: str) -> str | None:
    """Generates a brand-new token, invalidating the old one immediately."""
    if not supabase:
        return None
    try:
        new_token = str(uuid.uuid4())
        supabase.table("users").update({"dashboard_token": new_token}).eq("id", internal_user_id).execute()
        return new_token
    except Exception as e:
        print(f"[DB] reset_dashboard_token failed: {e}")
        return None


# ── PIN management ────────────────────────────────────────────────────────────

def _hash_pin(pin: str) -> str:
    return hashlib.sha256(pin.encode()).hexdigest()


async def set_user_pin(internal_user_id: str, pin: str) -> bool:
    if not supabase:
        return False
    try:
        supabase.table("users").update({"pin_hash": _hash_pin(pin)}).eq("id", internal_user_id).execute()
        return True
    except Exception as e:
        print(f"[DB] set_user_pin failed: {e}")
        return False


async def verify_user_pin(internal_user_id: str, pin: str) -> bool:
    if not supabase:
        return False
    try:
        result = supabase.table("users").select("pin_hash").eq("id", internal_user_id).execute()
        if not result.data or not result.data[0].get("pin_hash"):
            return False
        return result.data[0]["pin_hash"] == _hash_pin(pin)
    except Exception as e:
        print(f"[DB] verify_user_pin failed: {e}")
        return False


# ── Used by weekly digest ─────────────────────────────────────────────────────

async def get_all_users() -> list[dict]:
    if not supabase:
        return []
    try:
        result = supabase.table("users").select("id, phone_number").execute()
        return result.data if result.data else []
    except Exception as e:
        print(f"[DB] get_all_users failed: {e}")
        return []

# Set once, at runtime, the first time an insert is rejected for referencing a
# column migration 008 adds. Lets a deployment that hasn't run the migration
# keep ingesting instead of failing every write, and costs exactly one failed
# insert to discover. Restarting the process re-checks, so applying the
# migration takes effect on the next deploy without a code change.
_MIGRATION_008_MISSING = False

# Columns added by migrations 008 and 010. Listed together because the guard's
# job is the same for both: if the database predates either, drop the extras
# and still save the entry rather than failing the insert outright.
_MIGRATION_008_COLUMNS = ("facets", "embedding", "role", "role_reason", "role_confidence")


def _is_unknown_column_error(exc: Exception) -> bool:
    text = str(exc).lower()
    # PostgREST surfaces this as PGRST204 / Postgres 42703 depending on whether
    # the schema cache or the planner catches it first.
    if "42703" not in text and "pgrst204" not in text and "does not exist" not in text:
        return False
    return any(col in text for col in _MIGRATION_008_COLUMNS)


def _mark_migration_008_missing():
    global _MIGRATION_008_MISSING
    _MIGRATION_008_MISSING = True
    print(
        "[DB] facets/embedding columns not found — migration 008 has not been "
        "applied. Saving entries without them; apply the migration and restart "
        "to enable deferred classification."
    )


async def save_entry(
    user_id: str,
    input_type: str,
    original_input: str,
    cleaned_text: str,
    result,                     # AIProcessingResult
    source_url: str | None = None,
    source_type: str | None = None,
    facets: dict | None = None,
    embedding: list[float] | None = None,
    role: dict | None = None,
) -> str | None:
    """
    Saves a completed cognitive entry.
    Returns the entry UUID on success.

    facets/embedding are the shadow-mode columns from migration 008. Both are
    optional and default to None: the existing bucket + cognitive_mode fields
    are still written exactly as before, so a row with neither is a normal,
    fully-functional entry that the backfill worker can fill in later.
    """
    if not supabase:
        return None
    try:
        payload = {
            "user_id": user_id,
            "input_type": input_type,
            "cognitive_mode": result.cognitive_mode,
            "original_input": original_input,
            "source_url": source_url,
            "source_type": source_type,
            "cleaned_text": cleaned_text,
            "title": result.title,
            "summary": result.summary,
            "key_points": result.key_points,
            "bucket": result.suggested_bucket,
            "actionability_score": result.actionability_score,
            "processing_status": "completed",
        }

        # Only attach the migration-008 columns if this database actually has
        # them. Sending an unknown column makes PostgREST reject the whole
        # insert, which would take ingestion down completely on any deployment
        # where the migration hasn't been applied yet — a much worse outcome
        # than simply not recording facets.
        extras = {}
        if facets is not None:
            extras["facets"] = facets
        if embedding is not None:
            extras["embedding"] = embedding
        if role is not None:
            # Stored even when role["role"] is None — abstention is a real
            # answer ("no persona set"), distinct from "not computed yet", and
            # the reason explains which to the UI.
            extras["role"] = role.get("role")
            extras["role_reason"] = role.get("reason")
            extras["role_confidence"] = role.get("confidence")

        if extras and not _MIGRATION_008_MISSING:
            try:
                insert = supabase.table("cognitive_entries").insert(
                    {**payload, **extras}
                ).execute()
                return insert.data[0]["id"] if insert.data else None
            except Exception as e:
                if not _is_unknown_column_error(e):
                    raise
                # Latch it: without this every single insert would pay for a
                # failed round-trip before falling back.
                _mark_migration_008_missing()

        insert = supabase.table("cognitive_entries").insert(payload).execute()
        return insert.data[0]["id"] if insert.data else None
    except Exception as e:
        print(f"[DB] save_entry failed: {e}")
        return None


# ── Website credentials ───────────────────────────────────────────────────────

async def create_website_credential(
    user_id: str,
    site_name: str,
    email: str,
    password_encrypted: str,
    combination: str,
) -> dict | None:
    if not supabase:
        return None
    try:
        insert = (
            supabase.table("website_credentials")
            .insert({
                "user_id": user_id,
                "site_name": site_name,
                "email": email,
                "password_encrypted": password_encrypted,
                "combination": combination,
            })
            .execute()
        )
        return insert.data[0] if insert.data else None
    except Exception as e:
        print(f"[DB] create_website_credential failed: {e}")
        return None


async def get_website_credentials(user_id: str) -> list[dict]:
    if not supabase:
        return []
    try:
        result = (
            supabase.table("website_credentials")
            .select("id, site_name, email, combination, created_at, updated_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return result.data or []
    except Exception as e:
        print(f"[DB] get_website_credentials failed: {e}")
        return []


async def get_website_credential(user_id: str, credential_id: str) -> dict | None:
    if not supabase:
        return None
    try:
        result = (
            supabase.table("website_credentials")
            .select("*")
            .eq("user_id", user_id)
            .eq("id", credential_id)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        print(f"[DB] get_website_credential failed: {e}")
        return None


async def update_website_credential(user_id: str, credential_id: str, updates: dict) -> dict | None:
    if not supabase:
        return None
    try:
        result = (
            supabase.table("website_credentials")
            .update(updates)
            .eq("user_id", user_id)
            .eq("id", credential_id)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        print(f"[DB] update_website_credential failed: {e}")
        return None


async def delete_website_credential(user_id: str, credential_id: str) -> bool:
    if not supabase:
        return False
    try:
        result = (
            supabase.table("website_credentials")
            .delete()
            .eq("user_id", user_id)
            .eq("id", credential_id)
            .execute()
        )
        return bool(result.data)
    except Exception as e:
        print(f"[DB] delete_website_credential failed: {e}")
        return False