"use client";

import { createContext, useContext, type ReactNode } from "react";

/* The small print under the Sign Up button, when words for it have been
   published (Settings -> Safety and permission words). app/signup/layout.tsx
   asks the API on the server, so the page never shows one paragraph and then
   another. null: the page says its own, built-in words. */

const SignupWords = createContext<string | null>(null);

export function SignupWordsProvider({ html, children }: { html: string | null; children: ReactNode }) {
  return <SignupWords.Provider value={html}>{children}</SignupWords.Provider>;
}

export const usePublishedSignupWords = () => useContext(SignupWords);
