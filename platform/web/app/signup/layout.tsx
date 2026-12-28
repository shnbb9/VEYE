import type { ReactNode } from "react";
import { SignupWordsProvider } from "@/components/auth/signup-words";

/** The published small print, or null: nothing published, or the API away. The
 *  HTML is the API's own rendering of a checked document (app/words). */
async function publishedWords(): Promise<string | null> {
  const base = (process.env.VEYE_INTERNAL_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
  if (!base) return null;
  try {
    const response = await fetch(`${base}/api/v1/words/signup`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!response.ok) return null;
    const { html } = (await response.json()) as { html?: string };
    return html || null;
  } catch {
    return null;
  }
}

export default async function SignUpLayout({ children }: { children: ReactNode }) {
  return <SignupWordsProvider html={await publishedWords()}>{children}</SignupWordsProvider>;
}
