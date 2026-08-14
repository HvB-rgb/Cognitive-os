"""
Single-pass enrichment: summary + bucket + objective facets in one Groq call.

WHAT CHANGED AND WHY

Previously this ran a "confidence-gated ensemble": a Naive Bayes classifier
predicted a bucket, and if it cleared 0.85 the Groq call was skipped entirely.
That saved an API call by fabricating everything the classifier never knew —
title from the first six long words, summary from content[:200], and a
hardcoded cognitive_mode="learn" and actionability of 0.3. Measured against the
live model, ~42% of entries would have taken that path. It also shared one
global model across all users, so whichever user retrained last owned everyone's
predictions.

That whole layer is gone. One call, honest output.

The prompt also no longer ships a 16-bucket taxonomy with nine ALWAYS rules
arbitrating edge cases. That taxonomy asserted one worldview for every user
("celebrity chef clips → ALWAYS Entertainment"), which is exactly backwards for
a chef. Buckets are now the user's own topics, and the reader-dependent
question — is this learning or leisure for THIS person — is answered at read
time by profile.derive_role() from the facets returned here.
"""

import json
import re
from difflib import SequenceMatcher

from backend.config import get_settings
from backend.models.schemas import AIProcessingResult
from backend.services.facets import CONTENT_FORMS, TOPIC_VOCAB, validate_facets

# Buckets that describe the reader's relationship to content rather than its
# subject. They are filtered out of the list offered to the model so new
# entries stop landing in them — but they remain perfectly valid in the
# database, and existing entries keep their bucket untouched. The corpus
# migrates forward as new entries arrive rather than by rewriting history.
ROLE_BUCKETS = {
    "Learning", "Entertainment", "Reflect", "Ideas",
    "Admin", "General", "Inbox", "Misc", "Miscellaneous",
}


def _topic_buckets(existing: list[str]) -> list[str]:
    return [b for b in (existing or []) if b not in ROLE_BUCKETS]


# Topic -> bucket name, used only to rescue an entry whose suggested bucket was
# rejected. Deliberately minimal: it maps the vocabulary to a readable Title
# Case name and is NOT a taxonomy — nothing here constrains what the model may
# propose, it only names a fallback.
def _bucket_from_topics(entry_topics: list[str], existing: list[str]) -> str:
    """Prefer an existing bucket that already holds one of these topics."""
    for t in entry_topics:
        for b in existing:
            if b.lower() == t.lower() or b.lower() == t.replace("-", " ").lower():
                return b
    if entry_topics:
        return entry_topics[0].replace("-", " ").title()
    return existing[0] if existing else "Unsorted"


async def process_with_ai(
    content: str,
    existing_buckets: list[str],
    user_id: str = None,
    profile: dict | None = None,
    bucket_profiles: dict[str, list[str]] | None = None,
) -> AIProcessingResult:
    """
    One Groq call returning summary, bucket and facets together.

    `profile` is the user's persona. It biases the bucket choice only — the
    facets returned are objective and must not depend on it, so that the same
    content facets identically for every user (see facets.py).

    `bucket_profiles` maps each bucket to the topics it already holds, from
    database.get_bucket_topic_profiles(). Optional: without it buckets appear
    as bare names, which works but lets loosely-named ones drift into
    catch-alls.
    """
    settings = get_settings()

    if settings.groq_api_key:
        result = await _process_groq(content, existing_buckets, profile, bucket_profiles)
    elif settings.openai_api_key:
        result = await _process_openai(content, existing_buckets, profile, bucket_profiles)
    else:
        result = _process_mock(content, existing_buckets)

    return _validate_and_fix_result(result, content, existing_buckets, bucket_profiles)


def _describe_buckets(
    buckets: list[str],
    bucket_profiles: dict[str, list[str]] | None,
) -> str:
    """
    Render each bucket alongside what it actually contains.

    A bare list of names made the model guess what a word like "Lifestyle"
    meant to this user, and it drifted into a catch-all. Showing the topics
    already filed there anchors it — without reintroducing definitions we
    invented, which is what made the old prompt impose one worldview on
    everyone.
    """
    if not buckets:
        return "  (none yet — create the first one)"

    lines = []
    for b in buckets:
        topics = (bucket_profiles or {}).get(b)
        if topics:
            lines.append(f"  {b} — currently holds: {', '.join(topics)}")
        else:
            # New or unfaceted bucket: name only. Better than inventing a
            # description for something we have no evidence about.
            lines.append(f"  {b}")
    return "\n".join(lines)


def _build_prompt(
    content: str,
    existing_buckets: list[str],
    profile: dict | None = None,
    bucket_profiles: dict[str, list[str]] | None = None,
) -> str:
    """
    ~350 tokens, down from ~1790.

    Three deliberate structural choices:

    1. Content goes LAST. It used to sit at line 82 of 113, buried under sixty
       lines of rules with thirty more after it — the worst position for the
       one thing being classified.
    2. No invented bucket definitions. The old prompt defined 16 buckets while
       the user typically had 8, so it simultaneously said "reuse existing
       buckets" and handed the model eight it was implicitly invited to create.
    3. But buckets aren't bare names either — each is shown with the topics it
       already holds, derived from the user's own entries. Names alone left
       "Lifestyle" undefined and it became a dumping ground.
    """
    from backend.services.profile import persona_prompt_block

    topics = _topic_buckets(existing_buckets)

    return f"""Organise one saved item for this person's knowledge base.

ABOUT THEM:
{persona_prompt_block(profile)}

THEIR BUCKETS:
{_describe_buckets(topics, bucket_profiles)}

BUCKET RULES:
- A bucket is a TOPIC — what the content is about. Never how useful or
  entertaining it was; that is judged separately and is not your job.
- Reuse one of their buckets whenever the content plausibly fits. Match on
  what the bucket already holds, not on the name alone.
- Only invent a new one if the content genuinely belongs to no existing bucket.
  Prefer reuse: a bucket holding "health" is the right home for a sleep or
  nutrition item, not a reason to create "Sleep".
- New bucket names: 1-2 words, Title Case, a subject broad enough that more
  items will land in it later.
- Never "General", "Misc", "Learning", "Entertainment" or "Ideas" — those
  describe a reaction, not a subject.
- Their persona above tells you what they care about, which may make a
  specific bucket obviously right. It must NOT change the facets below.

FACETS — describe the content itself, exactly as you would for any reader:
- topics: 1-3 from [{", ".join(TOPIC_VOCAB)}]
- content_form: exactly one of these — they are easy to confuse:
    tutorial    steps or a procedure someone could follow
    explainer   explains WHY or HOW something works, gives a mechanism
    reference   a durable fact, statistic, spec or protocol to look up later
    report      a SPECIFIC EVENT that happened at a SPECIFIC TIME
    opinion     someone arguing a position or evaluating something
    personal    the saver's own words — journal, note-to-self, own experience
    promotional selling or advertising
    noise       verification code, clipboard junk
  "report" is over-used. Only use it for an event with a date. "A study found
  walking reduces mortality" is reference. "Caffeine spikes cortisol because…"
  is explainer. "I stayed in Lisbon and it was cheap" is personal.
- entities: up to 5 specific named things (techniques, people, products)
- depth: 0.1 headline only, 0.5 practical detail, 0.9 rigorous and technical
- is_instructional: does it teach a skill someone could apply?
- requires_action: does it contain a concrete task or deadline?

WRITING:
- title: max 8 words, specific
- summary: 2-3 sentences giving the actual insight, not a description of what
  the content is
- key_points: 3 concrete points
- actionability_score: 0.1 nothing to do, 0.4 worth revisiting, 0.6 specific
  recommendation, 0.8 clear task, 0.9 urgent

CONTENT:
{content}

Return one JSON object with exactly these 5 top-level keys. "key_points" holds
EXACTLY 3 strings and nothing else — never put the facets object inside it.

{{"title": "string", "summary": "string", "key_points": ["string", "string", "string"], "actionability_score": 0.1, "suggested_bucket": "string", "facets": {{"topics": ["string"], "content_form": "string", "entities": ["string"], "depth": 0.5, "is_instructional": false, "requires_action": false}}}}"""


def _mode_from_facets(facets: dict | None) -> str:
    """
    Derive cognitive_mode instead of asking for it.

    The old prompt asked the model to pick learn/think/reflect, which is a
    judgement about the reader dressed up as a property of the content. The
    content_form facet already carries the objective part, so this is a
    deterministic mapping and one less thing for the model to get wrong.
    """
    form = (facets or {}).get("content_form")
    if form == "personal":
        return "reflect"
    if form == "opinion":
        return "think"
    return "learn"


async def _process_groq(
    content: str,
    existing_buckets: list[str],
    profile: dict | None = None,
    bucket_profiles: dict[str, list[str]] | None = None,
) -> AIProcessingResult:
    settings = get_settings()
    try:
        from groq import AsyncGroq
        client = AsyncGroq(api_key=settings.groq_api_key)

        response = await client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[{"role": "user", "content": _build_prompt(content, existing_buckets, profile, bucket_profiles)}],
            # Was 0.3. Running the same 14 entries four times showed the same
            # item landing in four different buckets across runs, with four
            # different topic sets — and two copies of identical duplicated
            # content splitting between Business and Finance in a single run.
            # Classification wants reproducibility, not variety: the same
            # content should file the same way every time, or the corpus drifts
            # for no reason the user can see.
            temperature=0.1,
            max_tokens=700,
            # Previously absent here while the OpenAI path had it, so a single
            # markdown fence would throw in json.loads and silently drop the
            # entry into the mock path's arbitrary bucket.
            response_format={"type": "json_object"},
            reasoning_effort="low",
        )
        return _parse_response(response.choices[0].message.content)

    except Exception as e:
        print(f"[AI Engine] Groq failed: {e} — falling back to mock")
        return _process_mock(content, existing_buckets)


async def _process_openai(
    content: str,
    existing_buckets: list[str],
    profile: dict | None = None,
    bucket_profiles: dict[str, list[str]] | None = None,
) -> AIProcessingResult:
    settings = get_settings()
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key)

        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": _build_prompt(content, existing_buckets, profile, bucket_profiles)}],
            response_format={"type": "json_object"},
            temperature=0.3,
        )
        return _parse_response(response.choices[0].message.content)

    except Exception as e:
        print(f"[AI Engine] OpenAI failed: {e} — falling back to mock")
        return _process_mock(content, existing_buckets)


def _parse_response(raw: str) -> AIProcessingResult:
    """
    Tolerant parse.

    The model periodically flattens the nested facets object into the
    key_points array — an observed run had the whole facets dict as
    key_points[10], which failed Pydantic validation and dropped the entry into
    the mock path with no facets at all. Recovering it here is far better than
    losing a good extraction to a formatting slip.
    """
    data = json.loads(raw)

    raw_points = data.get("key_points") or []
    key_points: list[str] = []
    recovered_facets: dict | None = None
    for item in raw_points:
        if isinstance(item, str):
            key_points.append(item)
        elif isinstance(item, dict) and "topics" in item:
            # The facets object, misplaced into the list.
            recovered_facets = item
        # Anything else is dropped rather than coerced — a stray nested list
        # or number in key_points carries no meaning worth preserving.

    facets_raw = data.get("facets") or recovered_facets or {}
    if recovered_facets and not data.get("facets"):
        print("[AI Engine] Recovered facets from a malformed key_points array")

    facets = validate_facets(facets_raw)
    return AIProcessingResult(
        title=str(data.get("title") or "Captured thought"),
        summary=str(data.get("summary") or ""),
        key_points=key_points[:5],
        cognitive_mode=_mode_from_facets(facets),
        actionability_score=float(data.get("actionability_score", 0.3)),
        suggested_bucket=str(data.get("suggested_bucket") or ""),
        facets=facets,
    )


def _existing_bucket_holding(
    entry_topics: list[str],
    bucket_profiles: dict[str, list[str]] | None,
    candidates: list[str],
) -> str | None:
    """
    An existing bucket that already holds one of this entry's topics.

    This is the brake on bucket proliferation, and it lives in code rather than
    the prompt because prompt rules proved unsteerable here: asking for
    "specific over loose" produced a one-entry "Sleep" bucket for an item
    tagged `health` while `Health` sat right there, and softening the wording
    just traded that for the opposite failure.

    A topic match is objective and checkable, so it belongs in a guardrail.
    Prefers the bucket with the most overlap; ties go to the narrower one,
    since a focused bucket is a more meaningful home than a broad one.
    """
    if not entry_topics or not bucket_profiles:
        return None

    wanted = set(entry_topics)
    best, best_score, best_breadth = None, 0, 0
    for bucket in candidates:
        held = bucket_profiles.get(bucket)
        if not held:
            continue
        score = len(wanted & set(held))
        if score > best_score or (score == best_score and score > 0 and len(held) < best_breadth):
            best, best_score, best_breadth = bucket, score, len(held)

    return best if best_score > 0 else None


def _validate_and_fix_result(
    result: AIProcessingResult,
    content: str,
    existing_buckets: list[str],
    bucket_profiles: dict[str, list[str]] | None = None,
) -> AIProcessingResult:
    """Structural validation only — never overrides semantic decisions."""
    topics = _topic_buckets(existing_buckets)

    # Role buckets are filtered out of what we OFFER, but nothing stopped the
    # model inventing one anyway — an observed run had it propose "Learning",
    # which the new-bucket branch then happily accepted, quietly undoing the
    # whole point of filtering. Reroute by topic instead of taking the name.
    if result.suggested_bucket in ROLE_BUCKETS:
        entry_topics = (result.facets or {}).get("topics") or []
        rerouted = _bucket_from_topics(entry_topics, topics)
        print(
            f"[Guardrail] Rejected role bucket '{result.suggested_bucket}' → "
            f"'{rerouted}'"
        )
        result.suggested_bucket = rerouted

    if result.suggested_bucket and topics and result.suggested_bucket not in topics:
        close_match = _find_close_bucket(result.suggested_bucket, topics)
        if close_match:
            print(f"[Guardrail] Fuzzy match: '{result.suggested_bucket}' → '{close_match}'")
            result.suggested_bucket = close_match
        else:
            # Before minting a bucket, check whether an existing one already
            # holds this topic. Creating "Sleep" for a `health` item when
            # `Health` exists fragments the corpus one entry at a time.
            entry_topics = (result.facets or {}).get("topics") or []
            holder = _existing_bucket_holding(entry_topics, bucket_profiles, topics)
            if holder:
                print(
                    f"[Guardrail] '{result.suggested_bucket}' rejected — "
                    f"'{holder}' already holds {sorted(set(entry_topics) & set(bucket_profiles[holder]))}"
                )
                result.suggested_bucket = holder
            else:
                print(f"[Guardrail] New bucket accepted: '{result.suggested_bucket}'")

    if not result.suggested_bucket:
        result.suggested_bucket = topics[0] if topics else "Unsorted"

    generic_titles = {
        "summary", "overview", "content", "information",
        "article", "note", "captured thought",
    }
    if result.title.lower() in generic_titles:
        words = [w for w in content.split() if len(w) > 4][:6]
        if words:
            result.title = " ".join(words).capitalize()

    if result.key_points and all(len(kp) > 100 for kp in result.key_points):
        result.key_points = [kp[:80] + "..." for kp in result.key_points]

    return result


# Below this length, substring matching is more likely to be coincidence than
# similarity: "AI" is a substring of "Entertainment", which silently redirected
# every suggested AI bucket into Entertainment.
_MIN_SUBSTRING_LEN = 4


def _find_close_bucket(suggested: str, existing: list[str]) -> str | None:
    """
    Closest existing bucket, or None.

    Two fixes over the original: it returns the BEST match rather than the
    first one encountered (results no longer depend on bucket ordering), and
    the threshold is high enough that near-antonyms don't collide. At the old
    0.6, "Wealth" matched "Health" at 0.83.
    """
    s = suggested.lower().strip()
    if not s:
        return None

    best, best_score = None, 0.0
    for bucket in existing:
        b = bucket.lower()
        if len(s) >= _MIN_SUBSTRING_LEN and len(b) >= _MIN_SUBSTRING_LEN:
            if s in b or b in s:
                return bucket
        score = SequenceMatcher(None, s, b).ratio()
        if score > best_score:
            best, best_score = bucket, score

    return best if best_score >= 0.85 else None


def _process_mock(content: str, existing_buckets: list[str]) -> AIProcessingResult:
    """
    Emergency fallback when no provider is reachable.

    Returns no facets deliberately. A fabricated facet set would look identical
    to a real one downstream, and derive_role() would then produce a confident
    role from invented input — the exact failure this rewrite removes. With
    facets=None the entry is simply left for the backfill worker.
    """
    words = content.split()
    title_words = [w for w in words if len(w) > 4][:6]
    title = " ".join(title_words).capitalize() if title_words else "Captured thought"

    sentences = re.split(r"(?<=[.!?])\s+", content.strip())
    key_points = [s.strip() for s in sentences[:3] if len(s.strip()) > 10]
    if not key_points:
        key_points = ["Content captured", "Ready for review"]

    summary = " ".join(sentences[:2]) if len(sentences) >= 2 else content[:200]
    topics = _topic_buckets(existing_buckets)

    return AIProcessingResult(
        title=title,
        summary=summary[:300],
        key_points=key_points,
        cognitive_mode="learn",
        actionability_score=0.3,
        suggested_bucket=topics[0] if topics else "Unsorted",
        facets=None,
    )
