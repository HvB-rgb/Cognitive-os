import base64
import re

DEFAULT_PROMPT = (
    "Describe what's in this image in 1-3 sentences. If it contains readable "
    "text (a screenshot, a slide, an on-screen caption), transcribe the text "
    "verbatim instead of describing the layout."
)

# Was meta-llama/llama-4-scout-17b-16e-instruct, which now 404s with
# "does not exist or you do not have access to it". Every reel had been making
# three failing vision calls and silently losing all visual content — the
# failure is caught and logged, so nothing surfaced except thinner entries.
#
# qwen3.6-27b was the only multimodal model left on the account (checked
# against /v1/models). It's a reasoning model, so its replies open with a
# <think> block that has to be stripped.
#
# Overridable via config because this is the second time a hardcoded vision
# model has disappeared underneath us; changing it shouldn't need a code edit.
DEFAULT_VISION_MODEL = "qwen/qwen3.6-27b"

# Generous because reasoning tokens are spent before any answer appears. Too
# low and the response is pure <think> with the description truncated away.
MAX_TOKENS = 700

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _strip_reasoning(text: str) -> str:
    """
    Drop the model's reasoning block, keeping only the answer.

    Also handles an unterminated <think> — if the reply hit the token cap
    mid-thought there's no closing tag, and returning the raw reasoning as an
    image description would poison the entry's summary and facets.
    """
    cleaned = _THINK_RE.sub("", text)
    if "<think>" in cleaned.lower():
        return ""
    return cleaned.strip()


async def analyze_image(image_bytes: bytes, prompt: str = DEFAULT_PROMPT) -> str:
    """
    Describes an image (or reads any text in it) using a Groq vision model.
    Returns "" on failure so callers skip it without crashing the pipeline.
    """
    try:
        from groq import AsyncGroq
        from backend.config import get_settings

        settings = get_settings()
        if not settings.groq_api_key:
            return ""

        model = getattr(settings, "vision_model", None) or DEFAULT_VISION_MODEL
        client = AsyncGroq(api_key=settings.groq_api_key)
        b64_image = base64.b64encode(image_bytes).decode("utf-8")

        response = await client.chat.completions.create(
            model=model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_image}"}},
                ],
            }],
            temperature=0.3,
            max_tokens=MAX_TOKENS,
        )
        raw = (response.choices[0].message.content or "").strip()
        described = _strip_reasoning(raw)

        if not described:
            # Distinguish "model returned only reasoning" from a transport
            # failure — they need different fixes and both used to look
            # identical in the logs.
            print(f"[Vision] {model} returned no usable description "
                  f"({len(raw)} chars, likely all reasoning)")
        return described

    except Exception as e:
        print(f"[Vision] Image analysis failed ({e})")
        return ""
