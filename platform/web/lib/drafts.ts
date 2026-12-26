"use client";

import { useEffect, useRef, useState } from "react";

/* Words somebody is typing, kept in this tab's sessionStorage while they are
   typed. A session that expires mid-sentence sends the person to sign in and
   the page they were on goes with it; signing in brings them back to the same
   address, and the draft back into the box. Keyed per account and per place,
   so one person's draft never appears in another's box; cleared on a
   successful send and at sign-out. Never in the address. */

const PREFIX = "veye_draft:";

/** null while nobody is known: nothing is kept without an owner. */
export function draftKey(scope: string, owner: string | null | undefined, ...parts: (string | null | undefined)[]): string | null {
  if (!owner) return null;
  return PREFIX + [scope, owner, ...parts.map((part) => part ?? "")].join(":");
}

export function readDraft<T>(key: string | null): T | null {
  if (!key) return null;
  try {
    const raw = sessionStorage.getItem(key);
    return raw === null ? null : JSON.parse(raw) as T;
  } catch { return null; }
}

function writeRaw(key: string, serialized: string | null): void {
  try {
    if (serialized === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, serialized);
  } catch { /* storage full or unavailable: the box still works, without the safety net */ }
}

export function clearDraft(key: string | null): void {
  if (key) writeRaw(key, null);
}

/** Every draft this tab holds, at sign-out. */
export function clearAllDrafts(): void {
  try {
    for (let index = sessionStorage.length - 1; index >= 0; index -= 1) {
      const key = sessionStorage.key(index);
      if (key?.startsWith(PREFIX)) sessionStorage.removeItem(key);
    }
  } catch { /* nothing to clear */ }
}

/** Keeps `value` under `key` while it is not empty, and hands back what was
 *  kept once per key (`restore(null)` when there was nothing), after `ready`.
 *  Nothing is written for a key before its restore has run, so an empty box
 *  on the way in never wipes the draft it is about to be given. */
export function useDraft<T>(key: string | null, value: T, isEmpty: (value: T) => boolean,
                            restore: (saved: T | null) => void, ready = true): void {
  const restoredFor = useRef<string | null>(null);
  // Words typed before the restore could run (the page was still loading) are
  // written as soon as it has: otherwise nothing was kept until the next
  // keystroke, and a page left at that moment lost them (found by the browser
  // suite, 26 Dec 2026).
  const [restoredKey, setRestoredKey] = useState<string | null>(null);
  const serialized = isEmpty(value) ? null : JSON.stringify(value);

  useEffect(() => {
    if (!ready || !key || restoredFor.current === key) return;
    restoredFor.current = key;
    restore(readDraft<T>(key));
    setRestoredKey(key);
    // `restore` is read when the key arrives, not followed afterwards.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ready]);

  useEffect(() => {
    if (!key || restoredFor.current !== key) return;
    writeRaw(key, serialized);
  }, [key, serialized, restoredKey]);
}
