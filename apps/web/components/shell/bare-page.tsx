"use client";
/** Put inside every element that has `data-bare-page`. A layout effect, so it applies before paint, and it is undone
 *  when Next keeps a visited page mounted but hidden. */
import { useLayoutEffect } from "react";
import { markBare } from "./bare-mark";

export function BarePage(): null {
  useLayoutEffect(() => markBare(document.body), []);
  return null;
}
