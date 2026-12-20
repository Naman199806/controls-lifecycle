"use client";
/** Registers public/sw.js so the floor app opens without signal (brief 110). Since brief 294 the worker's scope is the whole
 *  app and it answers only the floor pages it lists (my work, capture, a machine, handover, rounds, the line screen). */
import { useEffect } from "react";
import { registerOfflineSw, SW_SCOPE as SCOPE, SW_URL as URL_ } from "../offline/register-sw";

export const SW_URL = URL_;
export const SW_SCOPE = SCOPE;

export function RegisterFloorSw() {
  useEffect(() => { registerOfflineSw(); }, []);
  return null;
}
