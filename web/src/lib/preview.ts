/**
 * Server only. The owner's preview on the public site (FLAGS.md CLOSE_KNIT_PREVIEW_KEY): /preview?key=… sets the
 * ck_preview cookie (app/preview/route.ts), and every API read this server makes for that browser carries the cookie's
 * value as X-Close-Knit-Preview. The API checks the key and turns the flags in CLOSE_KNIT_PREVIEW_FLAGS on for that
 * request alone, answering private, no-store; a wrong key is ignored there.
 */
import { createHash, timingSafeEqual } from "node:crypto";

export const PREVIEW_COOKIE = "ck_preview";
export const PREVIEW_HEADER = "x-close-knit-preview";
export const PREVIEW_KEY_MIN_LENGTH = 32;
/** How long the cookie lasts: a fortnight, then the owner opens the link again. */
export const PREVIEW_MAX_AGE_SECONDS = 14 * 24 * 60 * 60;

type HeaderReader = { get(name: string): string | null };

/** The ck_preview cookie of a request, or null. */
export function previewCookie(headers: HeaderReader): string | null {
  for (const part of headers.get("cookie")?.split(";") ?? []) {
    const [name, ...value] = part.trim().split("=");
    if (name === PREVIEW_COOKIE && value.length) return decodeURIComponent(value.join("=")) || null;
  }
  return null;
}

/** The header that carries the owner's preview to the API; none without the cookie. */
export function previewHeaders(headers: HeaderReader): Record<string, string> {
  const sent = previewCookie(headers);
  return sent ? { [PREVIEW_HEADER]: sent } : {};
}

/** True when `sent` is this server's preview key (constant time; a key under 32 characters turns the preview off). */
export function isPreviewKey(sent: string | null, key = process.env.CLOSE_KNIT_PREVIEW_KEY?.trim() ?? ""): boolean {
  if (!sent || key.length < PREVIEW_KEY_MIN_LENGTH) return false;
  const digest = (value: string) => createHash("sha256").update(value).digest();
  return timingSafeEqual(digest(sent), digest(key));
}
