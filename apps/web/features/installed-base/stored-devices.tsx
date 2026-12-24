"use client";
/** Brief 329: the devices already read from PLC files, robot files and asset registers, from the server. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PartChip } from "@/components/parts/part-chip";
import { Card, CardHeader, Skeleton, Table, Td, Th } from "@/components/ui/primitives";
import { deviceHref } from "@/features/plants/device-ref";
import { useLoad } from "@/features/plants/use-load";
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";

interface InstalledDevice {
  id: string; name: string; catalog_number: string; vendor: string; firmware: string | null;
  machine_id: string; machine_name: string; line_name: string;
}

export function StoredDevices({ needle }: { needle: string }) {
  const load = useLoad(async () => (API_CONFIGURED
    ? fetchAll<InstalledDevice>((path, o) => api.get(path, o), "/installed-devices")
    : []), []);
  const q = needle.trim().toLowerCase();
  const shown = load.data?.filter((d) => !q || [d.name, d.catalog_number, d.machine_name, d.line_name].some((v) => v.toLowerCase().includes(q)));
  if (load.error != null) return <ErrorNotice error={load.error} />;
  if (!API_CONFIGURED || (load.data && load.data.length === 0)) return null;
  return (
    <Card aria-label="Devices read from your files">
      <CardHeader title="Devices read from your files" subtitle={shown ? `${shown.length} saved on your machines` : "Loading…"} />
      {!shown ? <div className="px-4 py-3"><Skeleton className="h-10" /></div> : (
        <div className="max-h-96 overflow-auto">
          <Table>
            <thead><tr><Th>Device</Th><Th>Part</Th><Th>Machine</Th><Th>Line</Th></tr></thead>
            <tbody>
              {shown.map((d) => (
                <tr key={d.id} data-testid="stored-device">
                  <Td><Link className="font-medium text-ink hover:text-accent-strong hover:underline" href={deviceHref(d.id)}>{d.name}</Link></Td>
                  <Td>{d.catalog_number ? <PartChip catalog={d.catalog_number} /> : <span className="text-ink-muted">Not given</span>}</Td>
                  <Td><Link className="hover:underline" href={`/machines/${encodeURIComponent(d.machine_id)}/devices`}>{d.machine_name}</Link></Td>
                  <Td>{d.line_name}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </Card>
  );
}
