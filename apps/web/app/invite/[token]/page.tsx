"use client";
import { Suspense } from "react";
import { InviteAccept } from "@/features/line-members/invite-accept";

/** Landing page for an invite link (brief 190): who invited you, your role and lines, one button. */
export default function InvitePage() {
  return <Suspense fallback={null}><InviteAccept /></Suspense>;
}
