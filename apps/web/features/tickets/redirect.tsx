"use client";
/** Old work-order URLs (brief 179) land on their ticket: same id, same query string (a stop's prefill carries over). */
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { Loading } from "@/components/ui/states";

export function RedirectToTickets({ path }: { path: string }) {
  const router = useRouter();
  const q = useSearchParams();
  const search = q.toString();
  useEffect(() => { router.replace(`${path}${search ? `?${search}` : ""}`); }, [router, path, search]);
  return <Loading label="Opening tickets…" />;
}
