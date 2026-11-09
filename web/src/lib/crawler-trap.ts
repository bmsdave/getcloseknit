/**
 * The crawler trap (flag CLOSE_KNIT_TRAP_FREE_CRAWL, FLAGS.md; the bans live in the API: api/area_api/crawler_trap.py).
 * Every page links TRAP_PATH where people never see or follow it (components/crawler-trap-link.tsx) and robots.txt
 * disallows it in every group (lib/seo.ts robotsRules), so only a crawler that ignores robots.txt asks for it. The
 * proxy (src/proxy.ts) then tells the API, which bans the visitor for 24 hours unless it never bans them (team
 * traffic, verified good bots, assistants' ranges, a browser, a bot that names itself), and answers a banned
 * visitor's pages with 403: it asks the API, keeping each answer CLEAR_MS per address and user agent (an IPv4 ban
 * is the address with its user agent), so a ban made in another process, or lifted by the flag, holds here within
 * it. The API hears the visitor's user agent beside the internal key (X-Close-Knit-Agent), as page renders send a
 * bot's: the web server's own would hide a Claude-SearchBot. The API holds the flag; with the trap off it bans no
 * one. No API (demo, local) or no visitor address: nothing is asked. Imports nothing server-only: lib/seo.ts reads
 * TRAP_PATH.
 */
import { TtlCache } from "./ttl-cache";

export const TRAP_PATH = "/full-index";
const TRAP_API_PATH = "/api/v1/crawler-trap";
// What the API needs to decide: the visitor's address, and what marks team traffic or a browser (fetch metadata).
const PASSED = ["x-close-knit-team", "x-close-knit-team-key", "x-close-knit-team-user"];
// The visitor's fetch metadata goes under its own names: this server's fetch adds Sec-Fetch-Mode to every request.
const FETCH_METADATA = ["sec-fetch-site", "sec-fetch-mode", "sec-fetch-user", "sec-fetch-dest"];
const VISITOR_PREFIX = "x-close-knit-visitor-";
const INTERNAL_KEY_HEADER = "x-close-knit-internal";
const AGENT_HEADER = "x-close-knit-agent";
// Every answer is kept this long; one that could not be had (the API down or slow) this long, as "not banned".
const CLEAR_MS = 30_000;
const FAILED_MS = 5_000;
const CHECK_TIMEOUT_MS = 300;
const TRAP_TIMEOUT_MS = 2_000;
const BAN_SECONDS = 86_400;

/** When the visitor's ban ends (ms; null when not banned), and when to ask again. */
type Answer = { ends: number | null; until: number };

export interface TrapOptions {
  base: string | null;
  key: string | null;
  fetch: typeof fetch;
  now: () => number;
  cache: TtlCache<Answer>;
}

const answers = new TtlCache<Answer>(10_000, CLEAR_MS);

function defaults(): TrapOptions {
  // CLOSE_KNIT_API_URL, read as lib/evidence-service.ts evidenceServiceUrl reads it; the key as lib/server-render.ts.
  const base = process.env.CLOSE_KNIT_API_URL?.trim().replace(/\/+$/, "") || null;
  const key = process.env.CLOSE_KNIT_INTERNAL_KEY?.trim() || null;
  return { base, key, fetch: globalThis.fetch, now: Date.now, cache: answers };
}

export function isTrapPath(path: string): boolean {
  return path === TRAP_PATH || path.startsWith(`${TRAP_PATH}/`);
}

/** The visitor's address, as the API keys it (the reverse proxy's first hop); null without one. */
function visitor(headers: Headers): string | null {
  return headers.get("x-forwarded-for")?.split(",")[0]?.trim() || headers.get("x-real-ip")?.trim() || null;
}

/** Seconds left of the visitor's ban as the API answered; null when not banned or it could not answer. */
async function ask(method: "GET" | "POST", address: string, headers: Headers, options: TrapOptions): Promise<number | null> {
  const agent = headers.get("user-agent")?.slice(0, 512) ?? "";
  const sent: Record<string, string> = { "x-forwarded-for": address };
  for (const name of PASSED) {
    const value = headers.get(name);
    if (value) sent[name] = value;
  }
  for (const name of FETCH_METADATA) {
    const value = headers.get(name);
    if (value) sent[`${VISITOR_PREFIX}${name}`] = value;
  }
  if (options.key) Object.assign(sent, { [INTERNAL_KEY_HEADER]: options.key, [AGENT_HEADER]: agent });
  const cacheKey = `${address} ${agent}`;
  let banned: number | null = null;
  try {
    const answer = await options.fetch(`${options.base}${TRAP_API_PATH}`, {
      method, headers: sent, signal: AbortSignal.timeout(method === "GET" ? CHECK_TIMEOUT_MS : TRAP_TIMEOUT_MS),
    });
    if (answer.status === 403) banned = Math.max(1, Number(answer.headers.get("retry-after")) || BAN_SECONDS);
  } catch {
    // The API is down or slow: no one is banned for it, and it is asked again in a few seconds.
    options.cache.set(cacheKey, { ends: null, until: options.now() + FAILED_MS });
    return null;
  }
  const now = options.now();
  options.cache.set(cacheKey, { ends: banned ? now + banned * 1000 : null, until: now + CLEAR_MS });
  return banned;
}

/** A visitor followed TRAP_PATH: the API bans them; seconds of the ban, or null when they are not banned. */
export async function springTrap(headers: Headers, options: TrapOptions = defaults()): Promise<number | null> {
  const address = visitor(headers);
  return address && options.base ? ask("POST", address, headers, options) : null;
}

/** Seconds left of the visitor's ban, or null: the answer kept for their address and user agent, else the API's. */
export async function trapBanned(headers: Headers, options: TrapOptions = defaults()): Promise<number | null> {
  const address = visitor(headers);
  if (!address || !options.base) return null;
  const now = options.now();
  const kept = options.cache.get(`${address} ${headers.get("user-agent")?.slice(0, 512) ?? ""}`);
  if (kept && kept.until > now) return kept.ends !== null && kept.ends > now ? Math.ceil((kept.ends - now) / 1000) : null;
  return ask("GET", address, headers, options);
}
