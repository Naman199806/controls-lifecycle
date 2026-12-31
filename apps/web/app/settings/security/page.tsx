import Link from "next/link";
import { AiSwitchCard } from "@/features/ai-switch";
import { DeletionCard, ExportCard, RetentionCard } from "@/features/admin-data";
import { AuditExportCard, SsoCard } from "./cards";
import { MayRead } from "@/features/access/may-read";

/** Settings > Security (brief 111): what a plant's IT / OT security team asks for before a pilot. */
export default function SecuritySettingsPage() {
  return (
    <div className="space-y-4">
      <SsoCard />
      <AiSwitchCard />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MayRead read="/tenant/exports"><ExportCard /></MayRead>
        <AuditExportCard />
      </div>
      <RetentionCard />
      <MayRead read="/tenant/deletion-requests"><DeletionCard /></MayRead>
      <p className="text-sm text-ink">
        We record a few first-use steps to see where new people get stuck.{" "}
        <Link className="font-medium text-accent-strong underline" href="/settings/product-analytics">See what is recorded, or turn it off</Link>
      </p>
      <p className="text-xs text-ink-muted">
        Read-only toward your plant: nothing here, or anywhere in the product, writes to a PLC, MES or CMMS. The security
        pack for your IT / OT review is in docs/security.
      </p>
    </div>
  );
}
