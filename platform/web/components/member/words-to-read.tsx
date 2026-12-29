"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getWordsToRead, type WordsToRead } from "@/lib/member-api";
import styles from "./words-to-read.module.css";

/* When the team publishes new permission words, everybody who had said yes is
   asked to read them (owner, 28 Dec 2026). It is asked here, once on each
   visit: nothing is switched off, and nothing more is used, until the member
   has read them and agreed. A member it does not concern sees nothing, and so
   does one whose answer could not be loaded: Settings says it as well. */

const ASKS: Record<WordsToRead["key"], { text: string; href: string }> = {
  sprout_permission: {
    text: "The words about Sprout using your health information have changed. Until you agree to the new ones, Sprout uses no more than you agreed to before.",
    href: "/app/settings?section=privacy",
  },
  team_sharing: {
    text: "The words about sharing your health records with the Veye team have changed. What you agreed to before still stands.",
    href: "/app/sharing-request",
  },
};
const later = (item: WordsToRead) => `veye-words-later:${item.label}`;

export function WordsToReadNotice() {
  const [items, setItems] = useState<WordsToRead[]>([]);

  useEffect(() => {
    let live = true;
    getWordsToRead().then(({ items: found }) => {
      if (live) setItems(found.filter((item) => { try { return sessionStorage.getItem(later(item)) === null; } catch { return true; } }));
    }).catch(() => undefined);
    return () => { live = false; };
  }, []);

  if (!items.length) return null;
  return (
    <section className={styles.notice} aria-label="Please read" data-testid="words-to-read">
      {items.map((item) => (
        <div className={styles.row} key={item.key} data-testid={`words-to-read-${item.key}`}>
          <p>{ASKS[item.key].text}</p>
          <div className={styles.actions}>
            <Link className={styles.read} href={ASKS[item.key].href}>Read the new words</Link>
            <button className={styles.later} type="button" onClick={() => {
              try { sessionStorage.setItem(later(item), "1"); } catch { /* asked again on the next page instead */ }
              setItems((now) => now.filter((other) => other.key !== item.key));
            }}>Not now</button>
          </div>
        </div>
      ))}
    </section>
  );
}
