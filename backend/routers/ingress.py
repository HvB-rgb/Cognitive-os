from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Depends
from backend.models.schemas import IngestTextRequest, IngestResponse
from backend.config import get_settings, Settings
from backend.dependencies import get_current_user
from backend.services.media_router import route_payload
from backend.services.extractor import extract_url, is_reddit_url
from backend.services.ai_engine import process_with_ai
from backend.services.bucket_logic import apply_bucket_guardrail
from backend.services.profile import get_profile, derive_role
from backend.services import database
import traceback

# Embedding generation was removed pending a rebuild. When it returns, compute
# the vector after the guardrail (it needs the final title/summary/facets) and
# pass it to save_entry(embedding=...), which still accepts the argument.
# facets.embedding_text() is kept and is the helper that builds the string to
# embed — reuse it so live ingest and backfill stay in the same vector space.

router = APIRouter(prefix="/api/process", tags=["ingestion"])


async def _safe_profile(user_id: str | None) -> dict | None:
    """The persona biases bucket choice only. If it can't be loaded the entry
    still classifies fine — it just doesn't get the personalisation."""
    if not user_id:
        return None
    try:
        return await get_profile(user_id)
    except Exception as e:
        print(f"[Ingress] Profile fetch failed: {e}")
        return None


async def _safe_bucket_profiles(user_id: str | None) -> dict[str, list[str]] | None:
    """What each bucket already holds, for anchoring bucket choice. Optional —
    without it buckets appear as bare names and classification still works."""
    if not user_id:
        return None
    try:
        return await database.get_bucket_topic_profiles(user_id)
    except Exception as e:
        print(f"[Ingress] Bucket profile fetch failed: {e}")
        return None


@router.post("/text", response_model=IngestResponse)
async def process_text(
    payload: IngestTextRequest,
    current_user: dict = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    try:
        # The signed-in user is resolved from the X-Dashboard-Token header,
        # NOT the user_id in the body — otherwise any client could write into
        # someone else's account by sending their id. payload.user_id is
        # ignored (kept in the schema only for backward compatibility).
        db_user_id = current_user["id"]
        routed = route_payload(payload.payload_type, payload.raw_content)
        content = routed["cleaned_content"]
        source_url = content if routed["route"] == "link" else None
        source_type = "reddit" if source_url and is_reddit_url(source_url) else None

        # Step 3 — Extract if URL
        if routed.get("needs_extraction"):
            content = await extract_url(content)

        # Step 4 — Fetch real buckets from DB
        # Step 4 — Fetch real buckets from DB
        existing_buckets = []
        if db_user_id:
            try:
                existing_buckets = await database.get_user_buckets(db_user_id)
            except Exception as db_err:
                print(f"[Ingress Dynamic Warning] Supabase connection unreachable: {db_err}")

        # 🌟 THE DYNAMIC SAFETY BRIDGE
        # If your local connection drops out completely, seed core categories 
        # so your local ML classifier and Groq aren't forced to run completely blind!
        if not existing_buckets:
            existing_buckets = ["Business", "Finance", "Technology", "Health", "Learning", "Travel", "Entertainment", "Sports", "Reflect", "Ideas"]

        # Step 5 — One Groq call returns summary, bucket AND facets together.
        # The persona biases only the bucket; facets stay objective.
        # bucket_profiles describes each bucket by what it already holds, so
        # loosely-named ones don't become catch-alls.
        profile = await _safe_profile(db_user_id)
        bucket_profiles = await _safe_bucket_profiles(db_user_id)
        result = await process_with_ai(
            content, existing_buckets, user_id=db_user_id,
            profile=profile, bucket_profiles=bucket_profiles,
        )
        facets = result.facets

        # Step 6 — Bucket guardrail (uses the same profiles to merge
        # semantically rather than into an arbitrary bucket at the cap)
        result = apply_bucket_guardrail(result, existing_buckets, bucket_profiles)

        # Step 6b — Derive the role now and store it. Pure local computation,
        # no I/O or model call. Materialised because the frontend reads
        # Supabase directly and can't call this Python (see migration 010).
        role = derive_role(facets, profile)

        # Step 7 — Save to DB
        entry_id = None
        if db_user_id:
            await database.get_or_create_bucket(db_user_id, result.suggested_bucket)
            entry_id = await database.save_entry(
                user_id=db_user_id,
                input_type=routed["route"],
                original_input=payload.raw_content,
                cleaned_text=content,
                result=result,
                source_url=source_url,
                source_type=source_type,
                facets=facets,
                role=role,
            )
            await database.increment_bucket_count(db_user_id, result.suggested_bucket)

        return IngestResponse(
            entry_id=entry_id,
            status="completed",
            result=result,
            persisted=bool(entry_id),   # ← False if it was never actually saved
        )

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/voice", response_model=IngestResponse)
async def process_voice(
    audio_file: UploadFile = File(...),
    user_id: str = Form(None),
    current_user: dict = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
):
    allowed_types = {"audio/ogg", "audio/mpeg", "audio/mp3", "audio/wav", "audio/webm", "audio/mp4", "audio/x-m4a"}
    if audio_file.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {audio_file.content_type}")

    audio_bytes = await audio_file.read()
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio exceeds 25MB limit.")

    try:
        from backend.services.transcriber import transcribe_audio

        # Owner comes from the token, not the form field (see /text above).
        db_user_id = current_user["id"]

        transcript = await transcribe_audio(audio_bytes)
        existing_buckets = await database.get_user_buckets(db_user_id) if db_user_id else []

        profile = await _safe_profile(db_user_id)
        bucket_profiles = await _safe_bucket_profiles(db_user_id)
        result = await process_with_ai(
            transcript, existing_buckets, user_id=db_user_id,
            profile=profile, bucket_profiles=bucket_profiles,
        )
        facets = result.facets
        result = apply_bucket_guardrail(result, existing_buckets, bucket_profiles)
        role = derive_role(facets, profile)

        entry_id = None
        if db_user_id:
            await database.get_or_create_bucket(db_user_id, result.suggested_bucket)
            entry_id = await database.save_entry(
                user_id=db_user_id,
                input_type="voice",
                original_input=transcript,
                cleaned_text=transcript,
                result=result,
                facets=facets,
                role=role,
            )
            await database.increment_bucket_count(db_user_id, result.suggested_bucket)

        return IngestResponse(entry_id=entry_id, status="completed", result=result)

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    
'''from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Depends
from backend.models.schemas import IngestTextRequest, IngestResponse, AIProcessingResult
from backend.config import get_settings, Settings

router = APIRouter(prefix="/api/process", tags=["ingestion"])

@router.post("/text", response_model=IngestResponse)
async def process_text(
    payload: IngestTextRequest,
    settings: Settings = Depends(get_settings),
):
    try:
        return IngestResponse(
            status="completed",
            result=AIProcessingResult(
                title=f"[MOCK] {payload.raw_content[:40]}",
                summary="Gateway live. AI engine not yet wired.",
                key_points=["Gateway operational", "Awaiting AI engine"],
                cognitive_mode="learn",
                actionability_score=0.5,
                suggested_bucket="Inbox",
            )
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/voice", response_model=IngestResponse)
async def process_voice(
    user_id: str = Form(...),
    audio_file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
):
    allowed_types = {"audio/ogg", "audio/mpeg", "audio/wav", "audio/webm"}
    if audio_file.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {audio_file.content_type}")

    audio_bytes = await audio_file.read()
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio exceeds 25MB limit.")

    return IngestResponse(status="pending")
'''