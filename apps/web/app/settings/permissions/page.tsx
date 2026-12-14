"use client";
import { MatrixView } from "@/features/permissions/matrix-view";
import { SecurityCard } from "@/features/permissions/security-card";
import { useIsAdmin } from "@/features/teams/use-admin";

export default function PermissionsSettingsPage() {
  const admin = useIsAdmin();
  return (
    <div className="space-y-4">
      <MatrixView />
      <SecurityCard admin={admin} />
    </div>
  );
}
