"use client";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { SupplierList } from "@/features/sourcing/suppliers";
import { API_CONFIGURED } from "@/lib/api";

export default function SuppliersPage() {
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Sourcing", href: "/sourcing" }, { label: "Suppliers" }]} />
      <PageHeader title="Suppliers" description="Your own list of who you buy parts from. Requests for quote go only to suppliers on it."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <SupplierList />
    </div>
  );
}
