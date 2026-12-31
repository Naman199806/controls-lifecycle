"use client";
/** Which OEM org the portal acts for: the user's first org (most OEM users have one). */
import type { ReactNode } from "react";
import { EmptyState, ButtonLink, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getOemMe } from "./api";
import type { Membership } from "./types";
import { useLoad } from "./use-load";
import { MayRead, NotForYou } from "@/features/access/may-read";

export function WithOrg({ children }: { children: (m: Membership, canWrite: boolean) => ReactNode }) {
  return <MayRead read="/oem/me" otherwise={<NotForYou />} loading={<Skeleton className="h-48" />}><Org>{children}</Org></MayRead>;
}

function Org({ children }: { children: (m: Membership, canWrite: boolean) => ReactNode }) {
  const { data, error } = useLoad(getOemMe, []);
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <Skeleton className="h-48" />;
  const m = data.orgs[0];
  if (!m) {
    return (
      <EmptyState title="You are not in an OEM organisation yet"
        body="The OEM portal is invite-only for now. Enter the invite code you were sent to join your organisation."
        action={<ButtonLink href="/oem/join" variant="primary">Enter invite code</ButtonLink>} />
    );
  }
  return <>{children(m, data.can_write && m.role !== "viewer")}</>;
}
