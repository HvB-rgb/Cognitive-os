import { NextResponse } from "next/server";
import { cookies } from "next/headers";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "";

/**
 * Pull a URL out of whatever the share sheet handed us.
 *
 * Android is inconsistent about which field carries the link. Instagram and
 * Chrome usually populate `url`, but a lot of apps — YouTube and most native
 * share sheets among them — put everything into `text` as "Some caption
 * https://…" and leave `url` empty. Reading only `url` works in testing and
 * then silently captures nothing from half the apps people actually share from.
 */
function extractUrl(text: string | null, url: string | null): string | null {
  if (url && url.trim()) return url.trim();
  if (!text) return null;
  const match = text.match(/https?:\/\/[^\s]+/);
  return match ? match[0] : null;
}

export async function POST(req: Request) {
  const token = (await cookies()).get("dashboard_token")?.value;
  if (!token) {
    return NextResponse.json(
      { error: "Not signed in.", needsAuth: true },
      { status: 401 }
    );
  }

  let body: { title?: string; text?: string; url?: string };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Bad request." }, { status: 400 });
  }

  const text = body.text ?? null;
  const link = extractUrl(text, body.url ?? null);

  // A share with no link at all is still worth keeping — someone selecting a
  // paragraph and sharing it is capturing a thought, not a bookmark. Fall back
  // to the raw text, and only give up if there's genuinely nothing.
  const raw = link ?? (text?.trim() || body.title?.trim() || "");
  if (!raw) {
    return NextResponse.json({ error: "Nothing to save." }, { status: 400 });
  }

  try {
    const res = await fetch(`${BACKEND_URL}/api/process/text`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        // The token never reaches the browser — it lives in an httpOnly
        // cookie and is forwarded here, server side.
        "X-Dashboard-Token": token,
      },
      body: JSON.stringify({
        payload_type: link ? "url" : "text",
        raw_content: raw,
      }),
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return NextResponse.json(
        { error: data.detail ?? "Couldn't save that." },
        { status: res.status }
      );
    }

    return NextResponse.json({
      ok: true,
      title: data.result?.title ?? null,
      bucket: data.result?.suggested_bucket ?? null,
      persisted: data.persisted ?? false,
    });
  } catch {
    return NextResponse.json(
      { error: "Couldn't reach the server." },
      { status: 502 }
    );
  }
}
