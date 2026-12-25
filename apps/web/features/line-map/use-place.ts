"use client";
/** The area or machine in view, kept in the address so Back works and a link opens the same place. */
import { usePathname, useSearchParams } from "next/navigation";
import { placeHref, readPlace, type Place } from "./focus";

export function usePlace() {
  const path = usePathname(), query = useSearchParams();
  const go = (place: Place) => {
    const href = placeHref(path, query.toString(), place);
    if (href !== placeHref(path, query.toString(), readPlace(query))) window.history.pushState(null, "", href);
  };
  return { place: readPlace(query), go };
}
