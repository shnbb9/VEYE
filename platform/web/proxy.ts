import { NextResponse } from "next/server";
import { contentSecurityPolicy } from "./lib/csp";

/* One job: where the "are you human" check is on, let the page load it.

   The policy in next.config.ts is fixed when the image is built, and it does
   not allow Cloudflare. The same image goes to every environment and the switch
   is the API's (its two Turnstile keys), so the API is asked here, at most once
   a minute. Off, or no answer yet: the response is left exactly as it is.

   Every page, not only those with a form: moving about inside the site does not
   load a new document, and a document keeps the policy it arrived with. */

const FRESH_MS = 60_000;
let on = false;
let askedAt = 0;
let asking: Promise<void> | null = null;

async function ask(): Promise<void> {
  const base = (process.env.VEYE_INTERNAL_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
  try {
    if (!base) return;
    const response = await fetch(`${base}/api/v1/human-check`, { cache: "no-store", signal: AbortSignal.timeout(1500) });
    if (response.ok) on = Boolean(((await response.json()) as { site_key: string | null }).site_key);
  } catch { /* keep what was last known; asked again in a minute */ } finally {
    askedAt = Date.now();
    asking = null;
  }
}

export async function proxy() {
  if (!asking && Date.now() - askedAt > FRESH_MS) asking = ask();
  // Only the first page after a start waits for the answer.
  if (askedAt === 0) await asking;
  const response = NextResponse.next();
  if (on) response.headers.set("Content-Security-Policy", contentSecurityPolicy(true));
  return response;
}

export const config = {
  matcher: [{
    // Pages: not the build's own files, and nothing with a file name.
    source: "/((?!_next/|api/|.*\\.[^/]*$).*)",
    missing: [{ type: "header", key: "next-router-prefetch" }, { type: "header", key: "rsc" }],
  }],
};
