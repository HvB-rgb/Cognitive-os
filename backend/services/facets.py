"""
Objective facet extraction.

The rule this module exists to enforce: NOTHING extracted here may depend on
who the user is.

ai_engine.py currently decides both what content is about AND what it means to
the reader, in one pass, with universal rules — "celebrity chef entertainment
clips → ALWAYS Entertainment". That rule is right for most people and exactly
backwards for a chef. It can't be fixed by rewording, because the two
judgements have different scopes: what content IS is the same for everyone,
what it MEANS is not.

So we extract only the first kind here. A cooking tutorial produces identical
facets for a chef and a lawyer:

    topics=["food", "cooking"], content_form="tutorial",
    is_instructional=True, depth=0.7

and the divergence (professional learning vs. leisure) is resolved at read time
in profile.py, where the user's identity is actually known.

Deliberately NOT extracted here: bucket, cognitive_mode. Both are read-time
derivations now. If you find yourself wanting to add "is this useful?" or "how
interesting is this?" — those are role judgements and belong in profile.py.
"""

import json

from backend.config import get_settings

# Bumped whenever the facet shape changes. Stored on every row so a later
# migration can find and re-extract rows written under an older schema
# instead of guessing which ones are stale.
FACET_SCHEMA_VERSION = 1

# Controlled vocabulary, not free text. Topics get matched against a user's
# professional_domains by set intersection, and free-form labels would drift
# ("cooking" / "culinary" / "food prep") until that intersection silently
# stopped matching anything.
#
# Note what is absent: Learning, Entertainment, Reflect, Ideas, Admin. Those
# were never topics — they're roles, which is precisely why the existing
# 16-bucket list produces the chef/lawyer collision. This vocabulary is
# topic-only and so is genuinely universal.
TOPIC_VOCAB = [
    "food", "cooking", "nutrition",
    "technology", "software", "hardware", "ai",
    "finance", "investing", "crypto",
    "business", "marketing", "sales", "startups",
    "health", "fitness", "medicine", "mental-health",
    "law", "politics", "history", "philosophy", "psychology", "science",
    "education", "career", "productivity",
    "art", "design", "music", "film", "writing", "gaming",
    "sports", "travel", "fashion", "beauty",
    "real-estate", "automotive", "parenting", "relationships",
    "news", "personal",
]

# How the content is packaged. Objective — you can tell a tutorial from an
# advert without knowing who's reading.
#
# REVISED after auditing 215 backfilled entries. The previous vocabulary had
# "news" defined as "reports an event", which the model treated as the default
# sink for any short declarative sentence. A spot check of 8 entries labelled
# news found 6 wrong: a cortisol/caffeine mechanism, a mortality statistic, a
# creatine dosing protocol, a first-person travel note, and an argument about
# education were all filed as news.
#
# That mattered because derive_role() sends `news` straight to "consume", so
# genuinely useful material was being demoted to leisure — and the resulting
# "60% of what you save is consumption" figure was an artifact of the label,
# not a fact about the user.
#
# Changes: "news" -> "report", narrowed to a specific event at a specific time.
# "reference" widened to cover durable facts, statistics and protocols, which
# is where most of the misfires actually belonged. "analysis", "discussion" and
# "review" collapse into "opinion" — three labels for "someone is arguing
# something" was a distinction the model could not make reliably on one
# sentence of text.
CONTENT_FORMS = [
    "tutorial",      # steps or a procedure you could follow
    "explainer",     # explains WHY or HOW something works
    "reference",     # durable facts, statistics, specs, protocols
    "report",        # a specific event that happened at a specific time
    "opinion",       # an argument or position someone is advancing
    "personal",      # the user's own words — journal, note-to-self
    "promotional",   # selling or advertising something
    "noise",         # OTP, clipboard junk, system output
]

# Superseded labels -> replacements, for migrating rows written under the old
# vocabulary without re-extracting them. "news" is deliberately absent: it was
# the broken one, so those rows need genuine re-extraction rather than a rename.
LEGACY_FORM_MAP = {
    "analysis": "opinion",
    "discussion": "opinion",
    "review": "opinion",
}


def _build_facet_prompt(content: str) -> str:
    return f"""You are a content analyst. Describe what this content IS.

Do NOT judge whether it is useful, educational, or entertaining. Those depend
on who is reading, and you do not know who that is. A cooking video gets the
same description whether a chef or a lawyer saved it.

TOPICS — choose 1 to 3 from this list, most specific first. Use only these:
{", ".join(TOPIC_VOCAB)}

CONTENT_FORM — choose exactly one. These are easy to confuse, so read them:
- tutorial: steps or a procedure someone could follow
- explainer: explains WHY or HOW something works, gives a mechanism
- reference: a durable fact, statistic, spec or protocol worth looking up later
- report: a SPECIFIC EVENT that happened at a SPECIFIC TIME
- opinion: someone is arguing a position or evaluating something
- personal: the saver's own words — journal, note-to-self, their own experience
- promotional: selling or advertising something
- noise: verification code, clipboard junk, system output

"report" is the most over-used label. Use it ONLY for an event with a date.
"A study found walking reduces mortality" is a reference, not a report.
"Caffeine spikes cortisol because..." is an explainer, not a report.
"I stayed in Lisbon and it was cheap" is personal, not a report.

ENTITIES — up to 5 specific named things: techniques, people, products,
companies, concepts. Proper nouns and domain terms, not generic words.

DEPTH — how thoroughly it treats its subject. This is about the CONTENT, not
the reader:
  0.1 = headline or single fact, no mechanism
  0.3 = surface overview, states what but not why
  0.5 = practical detail, enough to act on
  0.7 = explains mechanism, why it works
  0.9 = rigorous, technical, assumes background knowledge

IS_INSTRUCTIONAL — true if it teaches a skill or procedure someone could
apply. A recipe is instructional. A restaurant review is not.

REQUIRES_ACTION — true only if it contains a concrete task, deadline, or
follow-up for whoever saved it.

CONTENT:
{content}

Return ONLY this JSON, no markdown, no explanation:
{{
  "topics": ["topic1", "topic2"],
  "content_form": "one of the forms above",
  "entities": ["entity1", "entity2"],
  "depth": 0.1 to 0.9,
  "is_instructional": true or false,
  "requires_action": true or false
}}"""


def validate_facets(raw: dict) -> dict:
    """
    Coerce model output into the stored shape.

    Invalid topics are dropped rather than corrected. A hallucinated topic that
    isn't in TOPIC_VOCAB will never intersect a user's professional_domains, so
    keeping it adds noise to the GIN index for no retrieval benefit.
    """
    proposed = [str(t).strip().lower().replace(" ", "-") for t in (raw.get("topics") or [])]
    topics = [t for t in proposed if t in TOPIC_VOCAB][:3]

    # Everything the model proposed fell outside the vocabulary. Worth saying
    # out loud: an entry with no topics can't be matched to a bucket by
    # content, and one such case ("supplements" for a creatine note) landed in
    # an unrelated bucket. Recurring rejects are a signal TOPIC_VOCAB has a gap.
    if proposed and not topics:
        print(f"[Facets] All proposed topics outside vocabulary, dropped: {proposed}")

    form = raw.get("content_form")
    if form not in CONTENT_FORMS:
        form = None

    entities = [
        str(e).strip()
        for e in (raw.get("entities") or [])
        if str(e).strip()
    ][:5]

    try:
        depth = float(raw.get("depth", 0.5))
        depth = min(max(depth, 0.0), 1.0)
    except (TypeError, ValueError):
        depth = 0.5

    return {
        "schema_version": FACET_SCHEMA_VERSION,
        "topics": topics,
        "content_form": form,
        "entities": entities,
        "depth": depth,
        "is_instructional": bool(raw.get("is_instructional", False)),
        "requires_action": bool(raw.get("requires_action", False)),
    }


async def extract_facets(content: str) -> dict | None:
    """
    Returns the facet dict, or None if extraction wasn't possible.

    None is a valid outcome and callers must handle it. During shadow mode a
    failure here means the row simply has no facets yet — the existing bucket
    path is unaffected, and the backfill worker will pick the row up later.
    """
    if not content or not content.strip():
        return None

    settings = get_settings()
    if not settings.groq_api_key:
        return None

    try:
        from groq import AsyncGroq
        client = AsyncGroq(api_key=settings.groq_api_key)
        response = await client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[{"role": "user", "content": _build_facet_prompt(content[:4000])}],
            temperature=0.1,   # near-deterministic: facets are descriptive,
                               # and the same content should facet the same way
                               # every time or the backfill diverges from live
                               # ingest for no reason
            max_tokens=400,
            response_format={"type": "json_object"},
            reasoning_effort="low",
        )
        raw = json.loads(response.choices[0].message.content)
        return validate_facets(raw)

    except Exception as e:
        print(f"[Facets] Extraction failed: {e}")
        return None


def embedding_text(title: str | None, summary: str | None, facets: dict | None) -> str:
    """
    Build the string that actually gets embedded.

    search.py currently indexes `title + summary` only, which is a few dozen
    tokens per entry — thin enough that lexical matching has almost nothing to
    work with. Folding topics and entities in gives the vector real signal about
    subject matter, which is what similarity to a professional cluster depends on.
    """
    parts = [title or "", summary or ""]
    if facets:
        parts.append(" ".join(facets.get("topics") or []))
        parts.append(" ".join(facets.get("entities") or []))
    return " ".join(p for p in parts if p).strip()
