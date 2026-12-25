"use client";
/* eslint-disable @next/next/no-img-element -- data: URLs from the API; there is nothing for next/image to resize */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getPagePicture, getPlacePicture } from "./scan-api";

function Picture({ load, deps, alt, className }: { load: () => Promise<string>; deps: unknown[]; alt: string; className: string }) {
  const pic = useLoad(load, deps);
  if (pic.error != null) return <ErrorNotice error={pic.error} />;
  if (!pic.data) return <Skeleton className="h-10 w-full" />;
  return <img src={pic.data} alt={alt} className={className} />;
}

/** One page of a manual, as it looks. */
export function PagePicture({ machineId, documentId, page }: { machineId: string; documentId: string; page: number }) {
  return <Picture load={() => getPagePicture(machineId, documentId, page)} deps={[machineId, documentId, page]}
    alt={`Page ${page} of the manual`} className="w-full rounded-md border border-line bg-surface" />;
}

/** The place on a scanned page a value was read from, to compare with the value. */
export function PlacePicture({ machineId, id, what }: { machineId: string; id: string; what: string }) {
  return <Picture load={() => getPlacePicture(machineId, id)} deps={[machineId, id]}
    alt={`Picture of the place ${what} was read from`} className="max-w-full rounded-md border border-line bg-surface" />;
}
