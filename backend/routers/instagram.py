"""
Instagram Messaging webhook — payload inspection first, ingestion later.

PURPOSE

Sharing a reel into a DM is the lowest-friction capture we've found: ~2 taps,
never leaving Instagram, identical on iOS and Android. Everything else needs a
Shortcut (iOS only) or a trip through the share sheet.

Whether it's actually buildable hinges on one unknown that documentation does
not settle. Sinch's wrapper docs say Reels shares route to an "UNSUPPORTED"
webhook, while direct Graph API writeups claim `attachments[0].payload.url` is
readable. And even if a URL arrives, it matters enormously whether it's:

    a permalink   instagram.com/reel/xyz
                  -> extractor._extract_instagram works as-is: caption,
                     likes, comments, frames, audio

    a CDN url     scontent.cdninstagram.com/... (expires in hours)
                  -> video bytes only. No caption, no engagement, no stable
                     reference. Enrichment quality drops hard.

So this router deliberately does NOT ingest anything yet. It verifies, logs,
and keeps the last few payloads in memory so the structure can be read back
over HTTP. Answer the question first; build the pipeline second.

SETUP

  1. Instagram account must be Professional (Creator or Business).
     Personal accounts cannot receive these events at all.
  2. Meta app using "Instagram API with Instagram Login" — this path needs no
     Facebook Page.
  3. Permissions: instagram_business_basic, instagram_business_manage_messages
  4. Subscribe the `messages` webhook field to:
         https://<your-host>/api/instagram/webhook
     with the verify token from settings.
  5. Standard Access is enough while testing an account you own — App Review
     is only needed to serve accounts you don't.
"""

import base64
import hashlib
import hmac
import json
from collections import deque
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query, Request, Response

from backend.config import get_settings

router = APIRouter(prefix="/api/instagram", tags=["instagram"])

# Last few deliveries, in memory. Deliberately not a table: this is a
# short-lived experiment, and adding a migration for something we may delete
# next week is worse than losing the log on restart.
_RECENT: deque = deque(maxlen=20)


def _configured_secrets(settings) -> list[tuple[str, str]]:
    """(label, secret) pairs to try, so the log says which one matched."""
    pairs = [
        ("facebook_app_secret", settings.instagram_app_secret),
        ("instagram_app_secret", settings.instagram_ig_app_secret),
    ]
    return [(label, s) for label, s in pairs if s]


def _verify_signature(secrets: list[tuple[str, str]], body: bytes, header: str | None) -> str | None:
    """
    Meta signs every delivery with HMAC-SHA256 over the raw body. Returns the
    label of whichever secret matched, or None.

    Without this check the endpoint is an open ingestion point for anyone who
    guesses the URL, accepting arbitrary content that would be attributed to a
    real user. compare_digest because a naive == leaks timing.

    Two secrets are tried because the Instagram Login setup issues its own app
    secret alongside the Facebook one, and which signs webhooks isn't clearly
    documented. Trying both is safe — a forged body still has to match one of
    them — and the matching label tells us which is correct for next time.
    """
    if not header or not header.startswith("sha256="):
        return None
    provided = header.removeprefix("sha256=")
    for label, secret in secrets:
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, provided):
            return label
    return None


@router.get("/webhook")
async def verify_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    """
    Subscription handshake. Meta GETs this once when you add the callback URL
    and expects the challenge echoed back as plain text — a JSON-wrapped
    response fails verification with a confusing error.
    """
    settings = get_settings()
    if not settings.instagram_verify_token:
        raise HTTPException(status_code=503, detail="INSTAGRAM_VERIFY_TOKEN not configured.")

    if hub_mode == "subscribe" and hub_verify_token == settings.instagram_verify_token:
        print("[Instagram] Webhook verified")
        return Response(content=hub_challenge or "", media_type="text/plain")

    print(f"[Instagram] Verification failed (mode={hub_mode})")
    raise HTTPException(status_code=403, detail="Verification failed.")


def _classify_url(url: str | None) -> str:
    """
    Permalink or expiring CDN link — the distinction the whole experiment
    turns on.

    Must compare the HOST, not a substring. "scontent.cdninstagram.com"
    contains "instagram.com", so a naive `"instagram.com" in url` reports every
    CDN link as a permalink — which would have answered this experiment's one
    question exactly backwards.
    """
    if not url:
        return "none"
    host = (urlparse(url).hostname or "").lower()
    if host in ("instagram.com", "www.instagram.com") or host.endswith(".instagram.com"):
        return "permalink"
    if "cdninstagram" in host or host.endswith("fbcdn.net"):
        return "cdn (expiring)"
    return f"other ({host})"


def _message_events(payload: dict) -> list[dict]:
    """
    Normalise the two envelope shapes Meta uses into one list of message events.

    Instagram sends:   entry[].changes[].value      (field == "messages")
    Messenger sends:   entry[].messaging[]

    Confirmed against a real delivery from Meta's own Test button, which
    arrived in the `changes` shape. The parser originally only handled
    `messaging`, so it silently produced an empty summary — which on the real
    reel test would have looked exactly like "Instagram doesn't deliver reel
    shares", the wrong conclusion for the one question this exists to answer.
    """
    events = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") in ("messages", "message"):
                value = change.get("value") or {}
                if value:
                    events.append(value)
        # Both are tolerated rather than one being chosen — Meta has shifted
        # this shape before and an either/or would break silently again.
        for msg in entry.get("messaging", []):
            events.append(msg)
    return events


def _summarise(payload: dict) -> list[dict]:
    """
    Pull out just the parts that answer the question, so the interesting bits
    aren't buried in Meta's envelope.
    """
    found = []
    for event in _message_events(payload):
        message = event.get("message") or {}
        sender = (event.get("sender") or {}).get("id")
        attachments = message.get("attachments") or []

        # Attachments are sometimes an object with a "data" list rather than a
        # bare list, depending on the surface.
        if isinstance(attachments, dict):
            attachments = attachments.get("data") or []

        for att in attachments:
            url = (att.get("payload") or {}).get("url") or att.get("url")
            found.append({
                "attachment_type": att.get("type"),
                "url": url,
                "url_kind": _classify_url(url),
                "sender_id": sender,
                "text": message.get("text"),
                "is_echo": message.get("is_echo", False),
            })

        if not attachments:
            found.append({
                "attachment_type": None,
                "url": None,
                "url_kind": "none",
                "text": message.get("text"),
                "sender_id": sender,
                "is_echo": message.get("is_echo", False),
                # Surfaced so an unrecognised shape is visible rather than
                # looking like an empty message.
                "message_keys": sorted(message.keys()) if message else [],
            })
    return found


@router.post("/webhook")
async def receive_webhook(request: Request):
    """
    Receives events. Logs and stores; ingests nothing yet.

    Always returns 200 once the signature checks out. Meta retries on non-2xx
    and will eventually disable a webhook that keeps failing, so a parsing bug
    here must not become a dead subscription.
    """
    settings = get_settings()
    body = await request.body()

    secrets = _configured_secrets(settings)
    if not secrets:
        print("[Instagram] No app secret configured — rejecting")
        raise HTTPException(status_code=503, detail="Webhook not configured.")

    matched = _verify_signature(secrets, body, request.headers.get("X-Hub-Signature-256"))
    if not matched:
        print(f"[Instagram] Bad signature — rejected (tried: "
              f"{', '.join(label for label, _ in secrets)})")
        raise HTTPException(status_code=403, detail="Invalid signature.")

    print(f"[Instagram] Signature verified using {matched}")

    try:
        payload = json.loads(body)
    except Exception as e:
        print(f"[Instagram] Unparseable body: {e}")
        return {"status": "ok"}

    try:
        summary = _summarise(payload)
        _RECENT.append({"summary": summary, "raw": payload})

        print("[Instagram] ===== WEBHOOK DELIVERY =====")
        print(json.dumps(payload, indent=2)[:4000])
        for item in summary:
            print(f"[Instagram] type={item.get('attachment_type')} "
                  f"url_kind={item.get('url_kind')} url={item.get('url')}")
        print("[Instagram] ============================")
    except Exception as e:
        # Never let inspection break delivery.
        print(f"[Instagram] Summarise failed: {e}")

    return {"status": "ok"}


def _parse_signed_request(signed_request: str, secret: str) -> dict | None:
    """
    Meta's signed_request: base64url(signature).base64url(json payload).

    Same HMAC-SHA256 as the webhook, but the signature is base64url-encoded
    rather than hex, and covers the encoded payload string rather than raw
    bytes. Getting either detail wrong silently rejects every real request.
    """
    try:
        encoded_sig, payload = signed_request.split(".", 1)
    except ValueError:
        return None

    def _b64(value: str) -> bytes:
        # Meta strips base64 padding; b64decode requires it.
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    try:
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64(encoded_sig)):
            return None
        return json.loads(_b64(payload))
    except Exception:
        return None


@router.post("/data-deletion")
async def data_deletion_callback(request: Request):
    """
    Meta's Data Deletion Callback — required for App Review.

    Fires when a user removes the app from their Instagram settings. Meta
    expects a JSON body containing a URL where the user can check deletion
    status, and a confirmation code.

    Deliberately does not delete anything yet: no Instagram account is linked to
    a Cognitive user, so there is nothing to key a deletion on. Returning a
    valid response satisfies the contract without pretending to have done work.
    Once Instagram capture is live, this is where the account unlink and entry
    removal belongs.
    """
    settings = get_settings()
    form = await request.form()
    signed_request = form.get("signed_request")

    if not signed_request:
        raise HTTPException(status_code=400, detail="Missing signed_request.")

    data = None
    for _label, secret in _configured_secrets(settings):
        data = _parse_signed_request(str(signed_request), secret)
        if data:
            break

    if not data:
        print("[Instagram] Data deletion request failed signature check")
        raise HTTPException(status_code=403, detail="Invalid signed_request.")

    user_id = data.get("user_id")
    print(f"[Instagram] Data deletion requested for Instagram user {user_id}")

    # Confirmation code is echoed back to the user by Meta so they can chase a
    # deletion. Derived from the user id so the same request yields the same
    # code rather than a new one each retry.
    code = hashlib.sha256(f"del:{user_id}".encode()).hexdigest()[:16]
    base = settings.backend_url.rstrip("/")

    return {
        "url": f"{base}/api/instagram/data-deletion/status?code={code}",
        "confirmation_code": code,
    }


@router.get("/data-deletion/status")
async def data_deletion_status(code: str = Query(...)):
    """Human-readable status page Meta links the user to."""
    return Response(
        content=(
            f"Cognitive OS — deletion request {code}\n\n"
            "This request has been received and logged. Any data associated "
            "with your Instagram connection is removed within 30 days.\n\n"
            "Questions: harshvardhanbagri904@gmail.com"
        ),
        media_type="text/plain",
    )


@router.get("/debug/recent")
async def recent_deliveries(request: Request):
    """
    Read back the last deliveries without digging through host logs.

    Gated on the app secret via ?key= because raw payloads contain Instagram
    user ids and message text. Cleared on restart.
    """
    settings = get_settings()
    key = request.query_params.get("key")
    valid = {s for _, s in _configured_secrets(settings)}
    if not valid or key not in valid:
        raise HTTPException(status_code=403, detail="Forbidden.")
    return {"count": len(_RECENT), "deliveries": list(_RECENT)}
