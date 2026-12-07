/**
 * Synthetic lifecycle statuses for the offline demo catalog only (mock mode).
 * Not vendor data: shown with a "Sample data" label. With the API configured the dashboard
 * does not use this table; no endpoint returns per-device lifecycle yet, so those show Unknown.
 */
import { toLifecycleStatus, type LifecycleStatus } from "../ui/lifecycle";

const DEMO: Record<string, string> = {
  "1756-L61": "discontinued",
  "1756-ENBT": "end_of_life",
  "1756-OB16E": "active_mature",
  "1756-IB16": "active",
  "20G1ANC022JN0NNNNN": "active",
};

export function demoLifecycle(catalogNumber: string): LifecycleStatus {
  return toLifecycleStatus(DEMO[catalogNumber.trim().toUpperCase()]);
}
