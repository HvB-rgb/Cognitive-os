"""
Persona — and the read-time role derivation that depends on it.

facets.py describes content without knowing the reader. Here we know the
reader, so we can answer what it means to them:

    facets (objective, stored)  +  persona (who you are)  ->  role (derived)

Three distinct things the persona tracks, because they produce different roles
from the same content:

    professional_domains  what you do now       -> learn / reference
    aspiration_domains    what you're becoming  -> learn (you need this)
    interests             what you follow       -> explore

The aspiration axis matters more than it looks. A lawyer training to become a
chef should get cooking tutorials as LEARNING, not leisure — their current job
says nothing about it, and an interests-only model would file it as idle
browsing. Intent to change direction is exactly the signal a knowledge tool
should be picking up.

Because role is derived rather than stored, editing a persona re-sorts the
user's entire history immediately. There is no re-classification pass, because
nothing was ever classified.
"""

import json

from backend.config import get_settings
from backend.services.facets import TOPIC_VOCAB
from backend.services.supabase_client import supabase

# v2 added aspiration/aspiration_domains and replaced the vague `goals` with
# `learning_goals`. Old v1 rows still load — empty_profile() supplies the
# missing keys and the new fields simply read as empty.
PROFILE_SCHEMA_VERSION = 2

ROLES = [
    "learn",      # in a domain they work in or are moving toward
    "reference",  # their domain, material to look up rather than study
    "explore",    # a stated interest, but not a direction they're heading
    "consume",    # outside every declared domain — leisure
    "reflect",    # their own words, not someone else's content
    "admin",      # OTPs, clipboard junk
]

# Forms that are worth keeping to hand when they land in your field, even
# though they don't teach a procedure.
#
# This used to be a `depth >= 0.5` test, which turned out not to work. Measured
# across 215 backfilled entries, the model anchors depth hard: 88% of the
# corpus scored 0.1 or 0.3, `analysis` came back 0.3 for 81% of cases, and 0.9
# was never used at all. Only 12% of entries cleared 0.5, so the reference
# branch almost never fired.
#
# The ordering depth produces is right (tutorial 0.41 mean vs news 0.24), but
# the scale is compressed to the point of being useless as a threshold.
# content_form is a categorical judgement, so the decision hangs off that
# instead. depth is still stored — a reasonable tiebreaker or ranking signal,
# just not a gate.
#
# "opinion" is deliberately NOT here. An argument in your field is worth
# reading but isn't material you return to, and treating every take as
# reference is how a knowledge base fills up with things nobody looks at twice.
REFERENCE_FORMS = {"reference", "explainer"}


def empty_profile() -> dict:
    return {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "profession": None,           # free text: "chef"
        "professional_domains": [],   # vocab, inferred from profession
        "aspiration": None,           # free text: "restaurant owner"
        "aspiration_domains": [],     # vocab, inferred from aspiration
        "learning_goals": [],         # free text: "master pastry"
        "interests": [],              # vocab
    }


def _normalise_domains(values: list[str] | None) -> list[str]:
    """
    Keep only topics present in TOPIC_VOCAB.

    Strict on purpose: role derivation is a set intersection between the
    persona's domains and a facet's topics, so a domain outside the shared
    vocabulary can never match anything. It would sit in the profile looking
    meaningful while contributing nothing. Free-text intent is preserved
    separately in `profession` / `aspiration` / `learning_goals`.
    """
    if not values:
        return []
    seen, out = set(), []
    for v in values:
        key = str(v).strip().lower().replace(" ", "-")
        if key in TOPIC_VOCAB and key not in seen:
            seen.add(key)
            out.append(key)
    return out


async def infer_persona(
    profession: str | None = None,
    aspiration: str | None = None,
    learning_goals: list[str] | None = None,
    interests_text: str | None = None,
) -> dict:
    """
    Map free text onto the controlled vocabulary in one call.

    Exists because exact vocabulary matching is what makes derivation work,
    but asking someone to pick from a 43-item topic list is a hostile way to
    open an app. Users type naturally; this normalises behind the scenes.

    Returns suggestions only. The caller should let the user confirm before
    writing — a wrong professional domain silently mis-roles everything they
    save, which is worse than an empty profile because it looks like it works.
    """
    empty = {"professional_domains": [], "aspiration_domains": [], "interests": []}

    settings = get_settings()
    if not settings.groq_api_key:
        return empty
    if not any([profession, aspiration, learning_goals, interests_text]):
        return empty

    goals_text = ", ".join(learning_goals or [])
    prompt = f"""Map this person's description onto a fixed topic vocabulary.

Current job: {profession or "(not given)"}
Wants to become: {aspiration or "(not given)"}
Wants to learn: {goals_text or "(not given)"}
Interests: {interests_text or "(not given)"}

Use ONLY these topics:
{", ".join(TOPIC_VOCAB)}

professional_domains — topics their CURRENT job is in. 1-4, tight. A chef gets
food and cooking, not travel.

aspiration_domains — topics they are working TOWARD but aren't in yet. Include
what "wants to learn" implies. Leave empty if they gave no direction. Do not
repeat professional_domains here unless they're deepening in the same field.

interests — topics they follow for enjoyment, not for work or advancement.

Return ONLY this JSON:
{{"professional_domains": [], "aspiration_domains": [], "interests": []}}"""

    try:
        from groq import AsyncGroq
        client = AsyncGroq(api_key=settings.groq_api_key)
        response = await client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=250,
            response_format={"type": "json_object"},
            reasoning_effort="low",
        )
        raw = json.loads(response.choices[0].message.content)
        return {
            "professional_domains": _normalise_domains(raw.get("professional_domains")),
            "aspiration_domains": _normalise_domains(raw.get("aspiration_domains")),
            "interests": _normalise_domains(raw.get("interests")),
        }
    except Exception as e:
        print(f"[Profile] Persona inference failed: {e}")
        return empty


async def get_profile(user_id: str) -> dict:
    """Always returns a full-shaped profile — missing keys from older rows are
    filled from empty_profile() so callers never have to guard on version."""
    if not supabase:
        return empty_profile()
    try:
        result = (
            supabase.table("users")
            .select("profile")
            .eq("id", user_id)
            .single()
            .execute()
        )
        stored = (result.data or {}).get("profile") or {}
        return {**empty_profile(), **stored}
    except Exception as e:
        print(f"[Profile] Fetch failed: {e}")
        return empty_profile()


async def update_profile(
    user_id: str,
    profession: str | None = None,
    professional_domains: list[str] | None = None,
    aspiration: str | None = None,
    aspiration_domains: list[str] | None = None,
    learning_goals: list[str] | None = None,
    interests: list[str] | None = None,
) -> dict | None:
    """
    Partial update — only fields explicitly passed are touched.

    None means "leave alone", not "clear", so a partial form can't wipe fields
    it never rendered. Pass an empty list to genuinely clear a list field.
    """
    if not supabase:
        return None

    updated = await get_profile(user_id)

    if profession is not None:
        updated["profession"] = profession.strip() or None
    if aspiration is not None:
        updated["aspiration"] = aspiration.strip() or None
    if professional_domains is not None:
        updated["professional_domains"] = _normalise_domains(professional_domains)
    if aspiration_domains is not None:
        updated["aspiration_domains"] = _normalise_domains(aspiration_domains)
    if interests is not None:
        updated["interests"] = _normalise_domains(interests)
    if learning_goals is not None:
        updated["learning_goals"] = [
            str(g).strip() for g in learning_goals if str(g).strip()
        ][:5]

    updated["schema_version"] = PROFILE_SCHEMA_VERSION

    try:
        supabase.table("users").update({"profile": updated}).eq("id", user_id).execute()
        return updated
    except Exception as e:
        print(f"[Profile] Update failed: {e}")
        return None


def is_configured(profile: dict | None) -> bool:
    """True once there's enough to derive a role from. Until then derivation
    abstains and clients should prompt the user to finish setup."""
    if not profile:
        return False
    return bool(
        profile.get("professional_domains")
        or profile.get("aspiration_domains")
        or profile.get("interests")
    )


def persona_prompt_block(profile: dict | None) -> str:
    """
    The persona as the classifier prompt sees it.

    Free text rather than the vocab lists, because the model reads "training to
    become a pastry chef" far better than "aspiration_domains: [food]" — the
    vocab exists for set intersection in derive_role, not for prompting.
    """
    profile = profile or empty_profile()
    lines = []
    if profile.get("profession"):
        lines.append(f"- Currently: {profile['profession']}")
    if profile.get("aspiration"):
        lines.append(f"- Working toward: {profile['aspiration']}")
    if profile.get("learning_goals"):
        lines.append(f"- Actively learning: {', '.join(profile['learning_goals'])}")
    if profile.get("interests"):
        lines.append(f"- Follows for enjoyment: {', '.join(profile['interests'])}")

    if not lines:
        return "No persona on file — judge the content on its own terms."
    return "\n".join(lines)


async def recompute_roles(user_id: str, batch_size: int = 500) -> dict:
    """
    Re-derive and store the role for every one of this user's entries.

    Called when a persona changes. Because roles are materialised (see
    migration 010), editing a persona no longer re-sorts history for free — it
    has to be recomputed. This is what pays that cost.

    Pure local computation: derive_role does no I/O and makes no model call, so
    this is two queries and some arithmetic regardless of corpus size. Safe to
    run inline on a request at these volumes.

    Entries without facets are skipped rather than written as NULL. They may be
    awaiting the facet backfill, and overwriting a role with NULL would make an
    entry look deliberately unclassifiable when it is merely unprocessed.
    """
    if not supabase:
        return {"updated": 0, "skipped": 0}

    profile = await get_profile(user_id)

    try:
        rows = (
            supabase.table("cognitive_entries")
            .select("id, facets, role")
            .eq("user_id", user_id)
            .limit(batch_size)
            .execute()
        ).data or []
    except Exception as e:
        print(f"[Profile] recompute_roles fetch failed: {e}")
        return {"updated": 0, "skipped": 0, "error": str(e)}

    updated = skipped = unchanged = 0
    for row in rows:
        if not row.get("facets"):
            skipped += 1
            continue

        derived = derive_role(row["facets"], profile)
        # Skip the write when nothing moved — most entries keep their role
        # across a small persona edit, and a no-op UPDATE is still a round trip.
        if derived["role"] == row.get("role"):
            unchanged += 1
            continue

        try:
            supabase.table("cognitive_entries").update({
                "role": derived["role"],
                "role_reason": derived["reason"],
                "role_confidence": derived["confidence"],
            }).eq("id", row["id"]).execute()
            updated += 1
        except Exception as e:
            print(f"[Profile] role write failed for {row['id']}: {e}")

    print(f"[Profile] recompute_roles: {updated} updated, {unchanged} unchanged, "
          f"{skipped} without facets")
    return {"updated": updated, "unchanged": unchanged, "skipped": skipped}


def derive_role(facets: dict | None, profile: dict | None) -> dict:
    """
    The chef/lawyer resolution. Pure function — no I/O, no model call.

    Returns role, confidence, and a human-readable reason. The reason exists so
    that when a user disagrees we can show them why: "you listed food as
    professional" is a correctable statement in a way a bare label is not.

    Cheap by design — this runs per entry per page render, so it stays a set
    intersection and a few comparisons.
    """
    if not facets:
        return {"role": None, "confidence": 0.0, "reason": "no facets extracted"}

    form = facets.get("content_form")
    topics = set(facets.get("topics") or [])
    depth = facets.get("depth", 0.5)
    instructional = facets.get("is_instructional", False)

    # Reader-independent shortcuts: an OTP is admin for everyone, a journal
    # entry is reflection for everyone.
    if form == "noise":
        return {"role": "admin", "confidence": 0.95, "reason": "transient noise"}
    if form == "personal":
        return {"role": "reflect", "confidence": 0.9, "reason": "your own writing"}

    profile = {**empty_profile(), **(profile or {})}
    professional = set(profile.get("professional_domains") or [])
    aspiration = set(profile.get("aspiration_domains") or [])
    interests = set(profile.get("interests") or [])

    # Refuse to guess rather than defaulting to "consume". Defaulting is the
    # exact failure being fixed — it would hand the chef the lawyer's answer
    # with false confidence.
    if not (professional or aspiration or interests):
        return {
            "role": None,
            "confidence": 0.0,
            "reason": "persona not set — add your job and interests to sort this",
        }

    if topics & professional:
        overlap = ", ".join(sorted(topics & professional))
        if instructional:
            return {"role": "learn", "confidence": 0.9,
                    "reason": f"teaches {overlap}, which you work in"}
        if form in REFERENCE_FORMS:
            return {"role": "reference", "confidence": 0.75,
                    "reason": f"{overlap} {form} worth keeping to hand"}
        # In their field but neither instructional nor substantive — the news
        # and promotional end of their own industry. Still just consumption.
        return {"role": "consume", "confidence": 0.6,
                "reason": f"{overlap}, but it's {form}"}

    # Checked after professional, before interests: a direction you're actively
    # moving toward outranks something you merely follow.
    if topics & aspiration:
        overlap = ", ".join(sorted(topics & aspiration))
        if instructional or form in REFERENCE_FORMS:
            return {"role": "learn", "confidence": 0.85,
                    "reason": f"{overlap} — what you're working toward"}
        return {"role": "explore", "confidence": 0.7,
                "reason": f"{overlap}, your direction, but light"}

    if topics & interests:
        return {"role": "explore", "confidence": 0.8,
                "reason": f"{', '.join(sorted(topics & interests))} — a stated interest"}

    return {"role": "consume", "confidence": 0.7,
            "reason": "outside your domains and interests"}
