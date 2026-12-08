import { AuditTrail } from "@/features/compliance/audit-view";
import { ExportCard, RetentionCard } from "@/features/compliance/data-cards";

export default function AuditSettingsPage() {
  return (
    <div className="space-y-4">
      <AuditTrail />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <RetentionCard />
        <ExportCard />
      </div>
    </div>
  );
}
