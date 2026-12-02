// SPDX-License-Identifier: AGPL-3.0-or-later
// What the sketch editor knows about the input devices around it.
import { useEffect, useState } from "react";

/**
 * Once a pen has been seen in this page (any pen pointer event), touch no longer draws: a resting
 * palm or a finger pans and zooms the canvas instead. A device with no pen keeps drawing with the
 * finger. Module state on purpose: it outlives the editor, as the pen does.
 */
let pen = false;
export const penSeen = () => pen;
export const markPenSeen = () => {
  pen = true;
};
/** For tests. */
export const forgetPen = () => {
  pen = false;
};

const matches = (query: string): boolean =>
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(query).matches
    : false;

/** Subscribes to a media query; `fallback` is the answer where there is no `matchMedia`. */
export function useMediaQuery(query: string, fallback = false): boolean {
  const supported = typeof window !== "undefined" && typeof window.matchMedia === "function";
  const [value, setValue] = useState(() => (supported ? matches(query) : fallback));
  useEffect(() => {
    if (!supported) return;
    const mq = window.matchMedia(query);
    const on = () => setValue(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query, supported]);
  return value;
}

/** The main pointer is a finger or a pen (a tablet): big targets, the tool bar at the thumb. */
export const useCoarsePointer = () => useMediaQuery("(pointer: coarse)");

/** Phone width: the editor takes the whole screen there (Pen M99a-c). */
export const PHONE_MAX_WIDTH = 767;
export const useNarrowScreen = () => useMediaQuery(`(max-width: ${PHONE_MAX_WIDTH}px)`);

/** A phone: a narrow screen with a finger on it. A narrow desktop window keeps the in-node editor. */
export function usePhoneEditor(): boolean {
  const narrow = useNarrowScreen();
  const coarse = useCoarsePointer();
  return narrow && coarse;
}

const themeNow = (): "light" | "dark" =>
  typeof document !== "undefined" && document.documentElement.dataset.theme === "light"
    ? "light"
    : "dark";

/**
 * The host's theme (`<html data-theme>`; dark when it says nothing, like the web). A sketch with no
 * style of its own follows it, and changes with it.
 */
export function useHostTheme(): "light" | "dark" {
  const [theme, setTheme] = useState(themeNow);
  useEffect(() => {
    if (typeof MutationObserver === "undefined") return;
    const obs = new MutationObserver(() => setTheme(themeNow()));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  return theme;
}
