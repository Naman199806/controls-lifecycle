"use client";
/**
 * /add-data/table?line=…: bring any table (brief 145). A stop log in Excel, a SQL Server query result, an MES report
 * or a homegrown dashboard's export, imported as it is for one line. Read only toward plant systems; we never
 * connect to the plant's database.
 */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { getLine } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { TableImportView } from "@/features/table-import/table-import-view";

function BringAnyTable() {
  const params = useSearchParams();
  const id = params?.get("line") ?? "";
  const line = useLoad(() => (id ? getLine(id) : Promise.resolve(null)), [id]);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow={line.data?.name ?? "Add data"} title="Bring any table"
        description="No stop log in a CMMS? Bring the one you have: an Excel sheet, a SQL query result, an MES report. Rules place the columns, you confirm each one, and next week's export of the same shape imports with no questions." />
      {!id ? (
        <EmptyState title="Pick a line first" body="Stops, work orders and production counts are imported for one line at a time."
          action={<ButtonLink variant="primary" href="/lines">Open lines</ButtonLink>} />
      ) : (
        <TableImportView lineId={id} lineName={line.data?.name ?? null} />
      )}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><BringAnyTable /></Suspense>;
}
