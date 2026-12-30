/** Who a connection's source says it is (brief 377). Read only. Offline (no API configured): made-up sample data. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";

export type ConnectionIdentity = components["schemas"]["ConnectionIdentityOut"];
export type SourceIdentity = components["schemas"]["SourceIdentityOut"];

const words = (w: Partial<SourceIdentity>): SourceIdentity => ({
  manufacturer: null, product: null, product_uri: null, version: null, serial: null, certificate: null, broker: null,
  namespaces: [], nodes: [], ...w,
});

export const SAMPLE_IDENTITY = words({ manufacturer: "Sample Maker", product: "Sample OPC UA Server", version: "6.2",
  serial: "SAMPLE-0042", namespaces: ["urn:sample:filler-line-1"],
  certificate: "3f5a9c1e7b2d4860a1c3e5f7092b4d6f8a0c2e4f6081a3c5e7092b4d6f8a0c2e" });

function sample(connectionId: string): ConnectionIdentity {
  if (connectionId !== "conn-1") return { reported: false, identity: words({}), first_seen: null, last_seen: null, simulator: null, change: null };
  const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
  return {
    reported: true, identity: SAMPLE_IDENTITY, first_seen: ago(180), last_seen: ago(1), simulator: null,
    change: { kind: "another_device", fields: ["version", "serial"], at: ago(180),
      before: { ...SAMPLE_IDENTITY, version: "6.1", serial: "SAMPLE-0007" } },
  };
}

export async function getIdentity(connectionId: string): Promise<ConnectionIdentity> {
  if (!API_CONFIGURED) return sample(connectionId);
  return api.get<ConnectionIdentity>(`/connections/${encodeURIComponent(connectionId)}/identity`);
}
