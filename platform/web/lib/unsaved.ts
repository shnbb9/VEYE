"use client";

import { useEffect, useId } from "react";

/* Unsaved changes in a console editor (human test, 26 Dec 2026: changes in
   Companion Settings, the Seasonal look and Product settings vanished when the
   administrator left by the sidebar or a section tab). An editor says it has
   unsaved changes; closing the tab is warned by the browser, and leaving by a
   link inside the console is asked about by the console frame
   (components/admin/admin-chrome.tsx). */

const pending = new Set<string>();

/** Whether any editor on the page has unsaved changes. */
export function hasUnsavedChanges(): boolean {
  return pending.size > 0;
}

/** Forget them all: the person chose to leave without saving. */
export function forgetUnsavedChanges(): void {
  pending.clear();
}

export function useUnsavedChanges(changed: boolean): void {
  const id = useId();
  useEffect(() => {
    if (!changed) { pending.delete(id); return; }
    pending.add(id);
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => { pending.delete(id); window.removeEventListener("beforeunload", warn); };
  }, [changed, id]);
}
