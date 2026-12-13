/** Line data (brief 199): thin wrappers over the existing /connections API. Read-only toward the plant: the
 *  collector only reads; these calls set up sources, the signal map and read health. No call here writes a tag.
 *  With no API configured everything runs on the line simulator's sample tags. */
import {
  createConnection, getBrowse, getConnection, getHealth, getMap, listConnections, saveMap, simulateCollectorTest,
} from "@/features/connections/api";
import type { BrowseResult, Connection, ConnectionKind, Health, MapItem } from "@/features/connections/types";
import { API_CONFIGURED } from "@/lib/api";
import { sampleBrowse, type PreviewSample, sampleValue } from "./logic";

export const SAMPLE_MODE = !API_CONFIGURED;
type Machine = { id: string; name: string };

export interface SourceView { connection: Connection; map: MapItem[]; health: Health | null }

export async function loadSources(lineId: string): Promise<SourceView[]> {
  const conns = await listConnections(lineId);
  return Promise.all(conns.map(async (connection) => ({
    connection,
    map: await getMap(connection.id).catch(() => [] as MapItem[]),
    health: await getHealth(connection.id).catch(() => null),
  })));
}

export const addSource = (body: { line_id: string; kind: ConnectionKind; endpoint_label: string }, lineName: string) =>
  createConnection(body, lineName);

/** Test button: in sample mode the simulated collector answers; with an API the collector reports its own result,
 *  so this re-reads what it last said. */
export async function testSource(id: string): Promise<Connection> {
  if (SAMPLE_MODE) return simulateCollectorTest(id);
  return getConnection(id);
}

export async function browseTags(id: string, machines: Machine[]): Promise<BrowseResult> {
  if (SAMPLE_MODE) return sampleBrowse(machines);
  return getBrowse(id, machines);
}

export const saveMapping = saveMap;

/** One preview tick: sample mode simulates values; with an API it reads what the collector has uploaded for the
 *  saved map (the collector only reads tags that are in a saved map, and KPIs stay off until turned on). */
export async function previewTick(id: string, addresses: string[], tick: number): Promise<PreviewSample[]> {
  if (SAMPLE_MODE) {
    const seen = new Date().toISOString();
    return addresses.map((address) => ({ address, value: sampleValue(address, tick), seen }));
  }
  const items = await getMap(id);
  return items.map((m) => ({ address: m.address, value: m.last_value ?? null, seen: m.last_seen ?? null }));
}
