"""
Entry corrections.

Every bucket in the database was chosen by a model. This is the first surface
where a human can disagree, which matters more than it looks: without it the
system cannot improve from use, and any classifier trained on stored buckets is
just learning to imitate the current prompt, mistakes included.

The correction takes effect immediately and without retraining. bucket_profiles
is computed from the entries a bucket holds, so moving one entry changes what
the classifier is told that bucket contains on the very next ingest.
"""

from fastapi import APIRouter, Depends, HTTPException

from backend.dependencies import get_current_user
from backend.models.schemas import BucketCorrectionRequest, BucketCorrectionResponse
from backend.services import database

router = APIRouter(prefix="/api/dashboard/entries", tags=["entries"])


@router.get("/recent")
async def recent_entries(
    limit: int = 5,
    current_user: dict = Depends(get_current_user),
):
    """Newest entries first, so a client can offer 'fix the last one' without
    the user needing an id."""
    return {"entries": await database.get_recent_entries(current_user["id"], min(limit, 20))}


@router.patch("/{entry_id}/bucket", response_model=BucketCorrectionResponse)
async def correct_bucket(
    entry_id: str,
    payload: BucketCorrectionRequest,
    current_user: dict = Depends(get_current_user),
):
    result = await database.correct_entry_bucket(
        user_id=current_user["id"],
        entry_id=entry_id,
        new_bucket=payload.bucket,
        source="dashboard",
    )
    if result is None:
        # Same response whether the entry doesn't exist or belongs to someone
        # else — distinguishing them would confirm the existence of other
        # users' entry ids.
        raise HTTPException(status_code=404, detail="Entry not found.")

    return BucketCorrectionResponse(
        entry_id=entry_id,
        title=result.get("title"),
        from_bucket=result.get("from"),
        to_bucket=result["to"],
        unchanged=result.get("unchanged", False),
    )
