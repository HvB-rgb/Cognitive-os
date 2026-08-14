"""
Persona intake.

Without a persona, derive_role() abstains — so these endpoints are the
prerequisite for deferred classification doing anything useful, not a
settings-page nicety.

Signup flow:
    1. user types job / aspiration / what they want to learn / interests
    2. POST /infer   -> maps that free text onto the topic vocabulary
    3. user confirms or edits
    4. PATCH /       -> writes it

Step 2 exists because exact vocabulary matching is what makes role derivation
work, but making someone pick from a 43-item topic list is a hostile first
screen.
"""

from fastapi import APIRouter, Depends, HTTPException

from backend.dependencies import get_current_user
from backend.models.schemas import (
    PersonaInferRequest,
    PersonaInferResponse,
    ProfileResponse,
    ProfileUpdateRequest,
)
from backend.services import profile as profile_service
from backend.services.facets import TOPIC_VOCAB

router = APIRouter(prefix="/api/dashboard/profile", tags=["profile"])


def _to_response(profile: dict) -> ProfileResponse:
    return ProfileResponse(
        profession=profile.get("profession"),
        professional_domains=profile.get("professional_domains") or [],
        aspiration=profile.get("aspiration"),
        aspiration_domains=profile.get("aspiration_domains") or [],
        learning_goals=profile.get("learning_goals") or [],
        interests=profile.get("interests") or [],
        is_configured=profile_service.is_configured(profile),
    )


@router.get("", response_model=ProfileResponse)
async def read_profile(current_user: dict = Depends(get_current_user)):
    profile = await profile_service.get_profile(current_user["id"])
    return _to_response(profile)


@router.patch("", response_model=ProfileResponse)
async def write_profile(
    payload: ProfileUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    updated = await profile_service.update_profile(
        user_id=current_user["id"],
        profession=payload.profession,
        professional_domains=payload.professional_domains,
        aspiration=payload.aspiration,
        aspiration_domains=payload.aspiration_domains,
        learning_goals=payload.learning_goals,
        interests=payload.interests,
    )
    if updated is None:
        raise HTTPException(status_code=503, detail="Could not save profile.")

    # Roles are materialised, so a persona edit does not re-sort history by
    # itself — it has to be recomputed. Doing it inline is deliberate: the user
    # has just told us who they are and will look at their entries immediately,
    # and a background job would show them the OLD split for however long it
    # takes to run. derive_role does no I/O, so this is arithmetic over a few
    # hundred rows plus the writes for whatever actually moved.
    stats = await profile_service.recompute_roles(current_user["id"])
    print(f"[Profile] persona updated for {current_user['id']}: {stats}")

    return _to_response(updated)


@router.post("/infer", response_model=PersonaInferResponse)
async def infer_persona(
    payload: PersonaInferRequest,
    current_user: dict = Depends(get_current_user),
):
    """Maps free text onto topic vocabulary. Writes nothing — the client must
    PATCH the confirmed values separately."""
    inferred = await profile_service.infer_persona(
        profession=payload.profession,
        aspiration=payload.aspiration,
        learning_goals=payload.learning_goals,
        interests_text=payload.interests_text,
    )
    return PersonaInferResponse(
        professional_domains=inferred.get("professional_domains") or [],
        aspiration_domains=inferred.get("aspiration_domains") or [],
        interests=inferred.get("interests") or [],
        vocabulary=TOPIC_VOCAB,
    )


@router.get("/vocabulary")
async def read_vocabulary(current_user: dict = Depends(get_current_user)):
    """The controlled topic list, for building a picker. Auth-gated for
    consistency with the rest of the dashboard surface; it isn't secret."""
    return {"topics": TOPIC_VOCAB}
