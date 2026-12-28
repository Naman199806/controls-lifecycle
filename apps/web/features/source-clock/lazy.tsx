"use client";
/** ClockNote, fetched after the page: the line pages have little room in their first load. */
import dynamic from "next/dynamic";

export const ClockNote = dynamic(() => import("./clock-note").then((m) => m.ClockNote), { ssr: false });
