"use client";
/** The note, fetched after the page: several of these pages have little room in their first load. */
import dynamic from "next/dynamic";

export const RawKeptNote = dynamic(() => import("./note"), { ssr: false });
