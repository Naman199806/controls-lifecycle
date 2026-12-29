"use client";
/** The way in from the connect page, once values arrive. */
import Link from "next/link";
import { useMachineTestT } from "@/lib/i18n/machinetest";

export function MachineTestLink({ connectionId }: { connectionId: string }) {
  const { t } = useMachineTestT();
  return (
    <Link className="inline-flex min-h-10 items-center text-sm text-accent-strong hover:underline"
      href={`/settings/integrations/connections/test?id=${encodeURIComponent(connectionId)}`}>
      {t("machinetest.link")}
    </Link>
  );
}
