from pydantic import BaseModel, field_validator
from typing import Literal, Optional
from datetime import date

class IngestTextRequest(BaseModel):
    # user_id is ignored server-side (the owner is derived from the
    # X-Dashboard-Token header) — optional so lightweight clients like the
    # iOS Share shortcut only need to send payload_type + raw_content.
    user_id: Optional[str] = None
    payload_type: Literal["text", "url"] = "url"
    raw_content: str

    @field_validator("raw_content")
    @classmethod
    def must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Content cannot be empty.")
        return v[:4000]

class AIProcessingResult(BaseModel):
    title: str
    summary: str
    key_points: list[str]
    # Kept because the column and the analytics endpoints read it, but it is no
    # longer asked of the model — ai_engine derives it from facets. The
    # reader-dependent judgement it used to carry now lives in derive_role().
    cognitive_mode: Literal["learn", "think", "reflect"]
    actionability_score: float
    suggested_bucket: str
    # Objective content description (see services/facets.py). Optional so the
    # emergency mock path and any pre-facets caller still validate.
    facets: Optional[dict] = None

class IngestResponse(BaseModel):
    entry_id: Optional[str] = None
    status: Literal["completed", "pending", "failed"]
    result: Optional[AIProcessingResult] = None
    error: Optional[str] = None
    persisted: bool = True   # ← add this


# ── Website Credentials ─────────────────────────────────────────────────────

CombinationRule = Literal["initials", "symbol", "birthdate"]
BirthDatePart = Literal["day", "month", "year"]


class CombinationPreviewRequest(BaseModel):
    rules: list[CombinationRule]
    names: Optional[list[str]] = None
    symbol: Optional[str] = None
    birth_date: Optional[date] = None
    birth_date_parts: Optional[list[BirthDatePart]] = None


class CombinationPreviewResponse(BaseModel):
    combination: str


class WebsiteCredentialCreate(BaseModel):
    site_name: str
    email: str
    password: str

    # Either pass a pre-generated combination directly, or supply the
    # generation inputs below and let the server build it. Raw inputs
    # (names/symbol/birth_date) are used only to compute the string and
    # are not persisted.
    combination: Optional[str] = None
    combination_rules: Optional[list[CombinationRule]] = None
    names: Optional[list[str]] = None
    symbol: Optional[str] = None
    birth_date: Optional[date] = None
    birth_date_parts: Optional[list[BirthDatePart]] = None


class WebsiteCredentialUpdate(BaseModel):
    site_name: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None

    combination: Optional[str] = None
    combination_rules: Optional[list[CombinationRule]] = None
    names: Optional[list[str]] = None
    symbol: Optional[str] = None
    birth_date: Optional[date] = None
    birth_date_parts: Optional[list[BirthDatePart]] = None


class WebsiteCredentialResponse(BaseModel):
    id: str
    site_name: str
    email: str
    password_masked: str
    combination: str
    created_at: str
    updated_at: str


class WebsiteCredentialRevealResponse(BaseModel):
    id: str
    password: str


# ── Email/password signup ────────────────────────────────────────────────────

class SignupRequest(BaseModel):
    email: str
    password: str
    first_name: str
    last_name: str
    dob: date

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v

    @field_validator("email")
    @classmethod
    def email_not_empty(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v:
            raise ValueError("Enter a valid email address.")
        return v


class SignupResponse(BaseModel):
    id: str
    username: str
    email: str
    dashboard_token: str


class LoginRequest(BaseModel):
    username: str


class LoginResponse(BaseModel):
    id: str
    username: str
    first_name: str
    dashboard_token: str


# ── User profile (drives read-time role derivation) ──────────────────────────

class ProfileUpdateRequest(BaseModel):
    # Every field optional and None-means-untouched, so a partial form can't
    # wipe fields it never rendered. Pass [] to genuinely clear a list.
    profession: Optional[str] = None
    professional_domains: Optional[list[str]] = None
    aspiration: Optional[str] = None
    aspiration_domains: Optional[list[str]] = None
    learning_goals: Optional[list[str]] = None
    interests: Optional[list[str]] = None


class ProfileResponse(BaseModel):
    profession: Optional[str] = None
    professional_domains: list[str] = []
    aspiration: Optional[str] = None
    aspiration_domains: list[str] = []
    learning_goals: list[str] = []
    interests: list[str] = []
    # False until at least one domain or interest is set. Until then role
    # derivation abstains rather than guessing, so clients should treat this
    # as "prompt them to finish setup".
    is_configured: bool = False


class PersonaInferRequest(BaseModel):
    """Free-text persona intake. Every field optional — the signup form can
    submit whatever the user actually filled in."""
    profession: Optional[str] = None
    aspiration: Optional[str] = None
    learning_goals: Optional[list[str]] = None
    interests_text: Optional[str] = None

    @field_validator("profession", "aspiration", "interests_text")
    @classmethod
    def cap_length(cls, v: Optional[str]) -> Optional[str]:
        return v[:200] if v else v


class BucketCorrectionRequest(BaseModel):
    bucket: str

    @field_validator("bucket")
    @classmethod
    def must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Bucket name cannot be empty.")
        return v.strip()[:60]


class BucketCorrectionResponse(BaseModel):
    entry_id: str
    title: Optional[str] = None
    from_bucket: Optional[str] = None
    to_bucket: str
    # True when the entry was already in that bucket — the caller asked for a
    # move that was a no-op, which is not an error but shouldn't be logged as
    # a correction either.
    unchanged: bool = False


class PersonaInferResponse(BaseModel):
    # Suggestions only — the client should confirm before PATCHing. A wrong
    # professional domain silently mis-roles everything the user saves, which
    # is worse than leaving it unset because it looks like it's working.
    professional_domains: list[str] = []
    aspiration_domains: list[str] = []
    interests: list[str] = []
    vocabulary: list[str] = []