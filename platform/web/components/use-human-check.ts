"use client";

import { useCallback, useRef } from "react";
import { sendWithHumanCheck, startHumanCheck, type HumanCheck, type HumanHeaders } from "@/lib/human-check";

/** The "are you human" check for one form. Put
 *  `<div ref={human.box} className="human-check" hidden />` above its button and
 *  send through `human.send`. The check runs while that element is on screen;
 *  while it is off (lib/human-check.ts) the element stays hidden and empty. */
export function useHumanCheck() {
  const check = useRef<HumanCheck | null>(null);
  const box = useCallback((element: HTMLDivElement | null) => {
    check.current?.stop();
    check.current = element ? startHumanCheck(element) : null;
  }, []);
  const send = useCallback(<T,>(act: (headers: HumanHeaders) => Promise<T>) => sendWithHumanCheck(check.current, act), []);
  return { box, send };
}
