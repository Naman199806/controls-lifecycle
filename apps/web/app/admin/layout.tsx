import { Suspense } from "react";
import { AdminNav } from "@/features/tenants/admin-nav";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <div>
      {/* reads the path: only known at request time */}
      <Suspense fallback={null}><AdminNav /></Suspense>
      {children}
    </div>
  );
}
