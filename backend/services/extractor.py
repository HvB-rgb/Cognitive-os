import asyncio
import httpx
import re
from html import unescape
from urllib.parse import urlparse

async def extract_url(url: str) -> str:
    """
    Routes to YouTube, Instagram, Twitter/X, or article extractor by URL.
    """
    if _is_youtube(url):
        return await _extract_youtube(url)
    if _is_instagram(url):
        return await _extract_instagram(url)
    if _is_twitter(url):
        return await _extract_twitter(url)
    if is_reddit_url(url):
        return await _extract_reddit(url)
    return await _extract_article(url)


def _is_youtube(url: str) -> bool:
    return any(domain in url for domain in [
        "youtube.com/watch",
        "youtu.be/",
        "youtube.com/shorts",
    ])


def _is_instagram(url: str) -> bool:
    # /p/ covers photo and carousel posts. Without it those URLs fell through
    # to _extract_article, which hits Instagram's login wall and returns an
    # empty string — three entries in the corpus were saved with zero
    # cleaned_text that way, then classified from nothing (one ended up titled
    # "Instruction for Classification").
    #
    # _extract_instagram handles the no-video case fine: _pick_dash_urls
    # returns (None, None) for a photo post, _describe_frames and
    # _transcribe_reel_audio both short-circuit on None, and the caption plus
    # engagement counts still come back. Thin, but far better than empty.
    return any(domain in url for domain in [
        "instagram.com/reel/",
        "instagram.com/reels/",
        "instagram.com/p/",
    ])


def _is_twitter(url: str) -> bool:
    """Matches a single tweet on twitter.com or x.com. Hostname is parsed
    (not substring-matched) so lookalikes like netflix.com don't trip the
    'x.com' check."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    for prefix in ("www.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host in ("twitter.com", "x.com") and "/status/" in url


def is_reddit_url(url: str) -> bool:
    """Matches a Reddit thread on reddit.com or the redd.it shortener.
    Public (not prefixed with _) so ingress.py can reuse it to tag
    source_type without duplicating this check."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    for prefix in ("www.", "old.", "np.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host in ("reddit.com", "redd.it")


async def _extract_youtube(url: str) -> str:
    """Extract title + description from YouTube via yt-dlp."""
    try:
        import yt_dlp
        ydl_opts = {
            "quiet": True,
            "skip_download": True,
            "extract_flat": False,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            title = info.get("title", "")
            description = info.get("description", "")[:2000]
            channel = info.get("channel", "")
            duration = info.get("duration_string", "")

            content = f"""
Title: {title}
Channel: {channel}
Duration: {duration}

Description:
{description}
""".strip()

            return content[:4000]

    except Exception as e:
        print(f"[Extractor] YouTube extraction failed: {e}")
        return f"YouTube video: {url}"


N_FRAMES = 3


async def _extract_instagram(url: str) -> str:
    """
    Extract caption + engagement + visual/audio content from an Instagram
    Reel. Caption/engagement come from yt-dlp metadata; frames are sampled
    evenly across the clip and described via Groq vision; the audio track
    is transcribed via the existing Groq Whisper transcriber. Frame/audio
    enrichment can fail independently without failing the whole
    extraction — the caption alone is still useful content.
    """
    try:
        import yt_dlp
        ydl_opts = {
            "quiet": True,
            "skip_download": True,
            "extract_flat": False,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        print(f"[Extractor] Instagram extraction failed: {e}")
        return f"Instagram reel: {url}"

    uploader = info.get("uploader", "")
    description = info.get("description", "")[:2000]
    likes = info.get("like_count", 0)
    comments = info.get("comment_count", 0)

    video_url, audio_url = _pick_dash_urls(info.get("formats", []))

    frame_descriptions, transcript = await asyncio.gather(
        _describe_frames(video_url),
        _transcribe_reel_audio(audio_url),
    )

    sections = [
        f"Instagram Reel by {uploader}",
        f"Likes: {likes} | Comments: {comments}",
        "",
        "Caption:",
        description or "(none)",
    ]
    if frame_descriptions:
        sections += ["", "Visual content:"] + [f"- {d}" for d in frame_descriptions]
    if transcript:
        sections += ["", "Spoken audio:", transcript]

    return "\n".join(sections).strip()[:4000]


async def _extract_twitter(url: str) -> str:
    """
    Extract a tweet. Text comes from Twitter's public oEmbed endpoint
    (no auth, works for public tweets); if the tweet carries a video, it's
    additionally enriched with frame descriptions + an audio transcript via
    yt-dlp — the same path used for Instagram Reels. Each source can fail
    independently: a text-only tweet still yields the oEmbed text, and a
    video tweet whose oEmbed is blocked still yields the yt-dlp side.
    """
    author = ""
    text = ""

    # 1. Tweet text via oEmbed (public, no auth)
    try:
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
            resp = await client.get(
                "https://publish.twitter.com/oembed",
                params={"url": url, "omit_script": "1", "dnt": "true"},
                follow_redirects=True,
            )
            resp.raise_for_status()
            data = resp.json()
        author = data.get("author_name", "") or ""
        html = data.get("html", "") or ""
        text = re.sub(r"<[^>]+>", " ", html)
        text = unescape(re.sub(r"\s+", " ", text).strip())
    except Exception as e:
        print(f"[Extractor] Twitter oEmbed failed: {e}")

    # 2. Video enrichment via yt-dlp (no-op / expected failure for text tweets)
    uploader = ""
    yt_desc = ""
    frame_descriptions: list[str] = []
    transcript = ""
    try:
        import yt_dlp
        ydl_opts = {"quiet": True, "skip_download": True, "extract_flat": False}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        uploader = info.get("uploader", "") or info.get("uploader_id", "") or ""
        yt_desc = (info.get("description") or "")[:2000]
        video_url, audio_url = _pick_dash_urls(info.get("formats", []))
        frame_descriptions, transcript = await asyncio.gather(
            _describe_frames(video_url),
            _transcribe_reel_audio(audio_url),
        )
    except Exception as e:
        print(f"[Extractor] Twitter media extraction skipped (likely a text tweet): {e}")

    if not (text or yt_desc or frame_descriptions or transcript):
        return f"Tweet: {url}"

    sections = [f"Tweet by {author or uploader or 'unknown'}", "", "Text:", text or yt_desc or "(none)"]
    if frame_descriptions:
        sections += ["", "Visual content:"] + [f"- {d}" for d in frame_descriptions]
    if transcript:
        sections += ["", "Spoken audio:", transcript]

    return "\n".join(sections).strip()[:4000]


REDDIT_USER_AGENT = "CognitiveOS/1.0 (personal knowledge capture bot)"
MAX_REDDIT_COMMENTS = 15


async def _reddit_json_url(url: str) -> str:
    """Builds the public, unauthenticated JSON endpoint for a thread
    (append .json to the permalink). redd.it is a shortener that
    redirects to the canonical reddit.com permalink — resolved first so
    .json lands on the real path rather than the short one."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in ("redd.it", "www.redd.it"):
        async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": REDDIT_USER_AGENT}) as client:
            resp = await client.head(url, follow_redirects=True)
            parsed = urlparse(str(resp.url))

    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}.json"


async def _extract_reddit(url: str) -> str:
    """
    Extract a Reddit thread via Reddit's public JSON API — no auth needed
    for public posts. Pulls post title, selftext, and top-level comments
    (capped, sorted by score) into plain text for classification, in the
    same shape as the other link extractors. Private/deleted threads and
    rate-limiting degrade to a fallback string rather than failing the
    whole request, matching how the other extractors behave on failure.
    """
    try:
        json_url = await _reddit_json_url(url)
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": REDDIT_USER_AGENT}) as client:
            response = await client.get(json_url, follow_redirects=True)

            if response.status_code == 429:
                print(f"[Extractor] Reddit rate-limited: {url}")
                return f"Reddit thread (rate-limited, content unavailable): {url}"
            if response.status_code in (403, 404):
                print(f"[Extractor] Reddit thread private/deleted ({response.status_code}): {url}")
                return f"Reddit thread (private or deleted): {url}"

            response.raise_for_status()
            data = response.json()

        post = data[0]["data"]["children"][0]["data"]
        title = post.get("title", "")
        selftext = (post.get("selftext") or "")[:2000]
        subreddit = post.get("subreddit_name_prefixed", "")
        author = post.get("author", "")
        score = post.get("score", 0)
        num_comments = post.get("num_comments", 0)

        comments = []
        if len(data) > 1:
            for child in data[1]["data"]["children"]:
                if child.get("kind") != "t1":
                    continue
                c = child["data"]
                body = (c.get("body") or "").strip()
                if not body or body in ("[deleted]", "[removed]"):
                    continue
                comments.append((c.get("score", 0), c.get("author", ""), body))
        comments.sort(key=lambda c: c[0], reverse=True)
        top_comments = comments[:MAX_REDDIT_COMMENTS]

    except Exception as e:
        print(f"[Extractor] Reddit extraction failed: {e}")
        return f"Reddit thread: {url}"

    sections = [
        f"Reddit thread in {subreddit or 'unknown subreddit'}",
        f"Title: {title}",
        f"Posted by u/{author or 'unknown'} | Score: {score} | Comments: {num_comments}",
    ]
    if selftext:
        sections += ["", "Post body:", selftext]
    if top_comments:
        sections += ["", "Top comments:"]
        sections += [f"- (score {s}) u/{a or 'unknown'}: {b}" for s, a, b in top_comments]

    return "\n".join(sections).strip()[:4000]


def _pick_dash_urls(formats: list[dict]) -> tuple[str | None, str | None]:
    """Picks the lowest-bitrate video-only and audio-only DASH streams —
    enough resolution for frame description, minimal bandwidth."""
    video_fmts = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("url")]
    audio_fmts = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("url")]
    video_fmts.sort(key=lambda f: f.get("tbr") or 0)
    audio_fmts.sort(key=lambda f: f.get("tbr") or 0)
    video_url = video_fmts[0]["url"] if video_fmts else None
    audio_url = audio_fmts[0]["url"] if audio_fmts else None
    return video_url, audio_url


async def _describe_frames(video_url: str | None, n_frames: int = N_FRAMES) -> list[str]:
    if not video_url:
        return []

    import tempfile
    import os
    from backend.services.vision import analyze_image

    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", video_url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
        duration = float(stdout.decode().strip())
    except Exception as e:
        print(f"[Extractor] ffprobe failed: {e}")
        return []

    if duration <= 0:
        return []

    fps = n_frames / duration

    with tempfile.TemporaryDirectory() as tmpdir:
        out_pattern = os.path.join(tmpdir, "frame_%d.jpg")
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y", "-i", video_url, "-vf", f"fps={fps}",
                "-frames:v", str(n_frames), "-q:v", "4", out_pattern,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=30)
        except Exception as e:
            print(f"[Extractor] ffmpeg frame extraction failed: {e}")
            return []

        # Read every frame off disk first, then describe them together. The
        # frames are independent — nothing about frame 2 depends on frame 1 —
        # so awaiting them one at a time was paying three serial vision
        # round-trips per reel for no reason. A reel already costs 5 Groq
        # calls (3 vision + 1 whisper + 1 enrichment); this collapses the
        # vision portion to roughly one round-trip of wall clock.
        frames: list[bytes] = []
        for i in range(1, n_frames + 1):
            frame_path = os.path.join(tmpdir, f"frame_{i}.jpg")
            if not os.path.exists(frame_path):
                continue
            with open(frame_path, "rb") as f:
                frames.append(f.read())

        if not frames:
            return []

        # return_exceptions so one failed frame doesn't lose the other two —
        # partial visual context is still worth having, and analyze_image
        # already returns "" on its own internal failures.
        results = await asyncio.gather(
            *(analyze_image(frame) for frame in frames),
            return_exceptions=True,
        )

        descriptions = []
        for r in results:
            if isinstance(r, Exception):
                print(f"[Extractor] Frame description failed: {r}")
            elif r:
                descriptions.append(r)

        return descriptions


async def _transcribe_reel_audio(audio_url: str | None) -> str:
    if not audio_url:
        return ""

    try:
        async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
            response = await client.get(audio_url, follow_redirects=True)
            response.raise_for_status()
    except Exception as e:
        print(f"[Extractor] Reel audio download failed: {e}")
        return ""

    from backend.services.transcriber import transcribe_audio
    return await transcribe_audio(response.content)


async def _extract_article(url: str) -> str:
    """Extract clean text from a web article."""
    try:
        from readability import Document
        async with httpx.AsyncClient(
            timeout=15.0,
            headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            response = await client.get(url, follow_redirects=True)
            response.raise_for_status()

        doc = Document(response.text)
        clean = re.sub(r'<[^>]+>', ' ', doc.summary())
        clean = re.sub(r'\s+', ' ', clean).strip()
        return clean[:4000]

    except Exception as e:
        print(f"[Extractor] Article extraction failed: {e}")
        return url