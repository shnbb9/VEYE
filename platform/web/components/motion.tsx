"use client";

import { useLayoutEffect, useRef, type HTMLAttributes, type RefObject } from "react";
import { picture } from "@/components/use-exit-ghost";
import { prefersReducedMotion } from "@/lib/member-format";

/* The shared motion of the member app and the console (owner, 26 Dec 2026):
 * things open, close, come and go smoothly, what is around them moves along,
 * and nothing waits for any of it.
 *
 *   Fold            a part of the page that opens and closes
 *   useListMotion   a list whose rows come and go
 *   use-exit-ghost  a dialog, drawer or menu that closes
 *
 * The page is already in its final state when a movement starts: `hidden`,
 * aria-expanded, focus and the text are what they will be, so the keyboard, a
 * screen reader and the next click never wait. A new action takes over from
 * where the last movement was. With reduced motion there is none.
 *
 * Not for: a health value, a safety or error message, or the rows of a table. */

const EASE = "cubic-bezier(.2,.8,.2,1)";
export const FOLD_MS = 240;

const cannotMove = (el: Element) => prefersReducedMotion() || typeof el.animate !== "function" || document.hidden;

const SHUT: Keyframe = { height: "0px", paddingTop: "0px", paddingBottom: "0px", marginTop: "0px", marginBottom: "0px", borderTopWidth: "0px", borderBottomWidth: "0px", opacity: 0 };
function shapeOf(el: HTMLElement): Keyframe {
  const s = getComputedStyle(el);
  return { height: s.height, paddingTop: s.paddingTop, paddingBottom: s.paddingBottom, marginTop: s.marginTop, marginBottom: s.marginBottom,
    borderTopWidth: s.borderTopWidth, borderBottomWidth: s.borderBottomWidth, opacity: s.opacity };
}

/** A block that unfolds and folds away, taking what is below it along. A plain
 *  `<div hidden={!open}>` in every other respect. */
export function Fold({ open, children, ...rest }: Omit<HTMLAttributes<HTMLDivElement>, "hidden"> & { open: boolean; [data: `data-${string}`]: string | undefined }) {
  const ref = useRef<HTMLDivElement>(null);
  const was = useRef(open);
  const running = useRef<{ stop: () => void } | null>(null);
  const display = useRef("");
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const from = running.current ? shapeOf(el) : null;     // caught halfway: carry on from here
    running.current?.stop();
    if (open) display.current = getComputedStyle(el).display;
    if (was.current === open) return;
    was.current = open;
    if (cannotMove(el) || !display.current) return;
    // Already `hidden` when it folds: only its picture stays a moment longer, out of reach.
    if (!open) { el.style.setProperty("display", display.current, "important"); el.inert = true; }
    const full = shapeOf(el);
    el.style.overflow = "clip";
    const move = el.animate(open ? [from ?? SHUT, full] : [from ?? full, SHUT], { duration: FOLD_MS, easing: EASE });
    const stop = () => {
      window.clearTimeout(late);
      if (running.current?.stop !== stop) return;
      running.current = null;
      move.onfinish = move.oncancel = null;
      move.cancel();
      el.style.removeProperty("display"); el.style.removeProperty("overflow");
      el.inert = false;
    };
    const late = window.setTimeout(stop, FOLD_MS + 200);    // a page that is not on screen draws nothing
    running.current = { stop };
    move.onfinish = move.oncancel = stop;
  }, [open]);
  useLayoutEffect(() => () => running.current?.stop(), []);
  return <div {...rest} ref={ref} hidden={!open}>{children}</div>;
}

/** Rows ease in, a removed one fades where it was, the others close the gap and
 *  what is below the list follows. Only when some rows stay: a different list
 *  (another day, another page) is simply shown. For short lists, never tables. */
export function useListMotion(ref: RefObject<HTMLElement | null>, ms = 220) {
  const before = useRef<{ rows: Map<HTMLElement, { top: number; left: number; width: number; height: number }>; height: number } | null>(null);
  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) { before.current = null; return; }
    const at = list.getBoundingClientRect();
    const children = ([...list.children] as HTMLElement[]).filter((el) => !("leaving" in el.dataset));
    const rows = new Map(children.map((el) => { const r = el.getBoundingClientRect(); return [el, { top: r.top - at.top, left: r.left - at.left, width: r.width, height: r.height }]; }));
    const last = before.current;
    before.current = { rows, height: at.height };
    if (!last || cannotMove(list)) return;
    const come = children.filter((el) => !last.rows.has(el)), gone = [...last.rows].filter(([el]) => !rows.has(el));
    if (!come.length && !gone.length) return;
    // The first and the last row have nothing beside them to stay, and still come and go one at a time.
    if (come.length + gone.length > 1 && come.length === children.length) return;
    if (Math.abs(last.height - at.height) > 1) list.animate([{ height: `${last.height}px` }, { height: `${at.height}px` }], { duration: ms, easing: EASE });
    for (const [el, now] of rows) {
      const then = last.rows.get(el);
      if (!then) el.animate([{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: ms, easing: EASE });
      else if (Math.abs(then.top - now.top) > 1 || Math.abs(then.left - now.left) > 1) {
        el.animate([{ transform: `translate(${then.left - now.left}px, ${then.top - now.top}px)` }, { transform: "none" }], { duration: ms, easing: EASE });
      }
    }
    if (gone.length && getComputedStyle(list).position === "static") list.style.position = "relative";
    for (const [el, was] of gone) {
      const copy = picture(el);
      Object.assign(copy.style, { position: "absolute", margin: "0", top: `${was.top}px`, left: `${was.left}px`, width: `${was.width}px`, height: `${was.height}px` });
      list.append(copy);
      const leave = copy.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(.96)" }], { duration: ms * 0.7, easing: EASE, fill: "forwards" });
      leave.onfinish = leave.oncancel = () => copy.remove();
      window.setTimeout(() => copy.remove(), ms + 200);
    }
  });
}
