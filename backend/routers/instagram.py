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


def _verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """
    Meta signs every delivery with HMAC-SHA256 over the raw body.

    Without this check the endpoint is an open ingestion point for anyone who
    guesses the URL — and it accepts arbitrary content that would end up
    attributed to a real user. compare_digest because a naive == leaks timing.
    """
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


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


def _summarise(payload: dict) -> list[dict]:
    """
    Pull out just the parts that answer the question, so the interesting bits
    aren't buried in Meta's envelope when read from logs on a phone.
    """
    found = []
    for entry in payload.get("entry", []):
        for msg in entry.get("messaging", []):
            message = msg.get("message") or {}
            attachments = message.get("attachments") or []
            for att in attachments:
                url = (att.get("payload") or {}).get("url")
                found.append({
                    "attachment_type": att.get("type"),
                    "url": url,
                    "url_kind": _classify_url(url),
                    "sender_id": (msg.get("sender") or {}).get("id"),
                    "text": message.get("text"),
                    "is_echo": message.get("is_echo", False),
                })
            if not attachments and message.get("text"):
                found.append({
                    "attachment_type": None,
                    "text": message.get("text"),
                    "sender_id": (msg.get("sender") or {}).get("id"),
                    "is_echo": message.get("is_echo", False),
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

    if not settings.instagram_app_secret:
        print("[Instagram] INSTAGRAM_APP_SECRET not set — rejecting")
        raise HTTPException(status_code=503, detail="Webhook not configured.")

    if not _verify_signature(
        settings.instagram_app_secret, body, request.headers.get("X-Hub-Signature-256")
    ):
        print("[Instagram] Bad signature — rejected")
        raise HTTPException(status_code=403, detail="Invalid signature.")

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


@router.get("/debug/recent")
async def recent_deliveries(request: Request):
    """
    Read back the last deliveries without digging through host logs.

    Gated on the app secret via ?key= because raw payloads contain Instagram
    user ids and message text. Cleared on restart.
    """
    settings = get_settings()
    key = request.query_params.get("key")
    if not settings.instagram_app_secret or key != settings.instagram_app_secret:
        raise HTTPException(status_code=403, detail="Forbidden.")
    return {"count": len(_RECENT), "deliveries": list(_RECENT)}
