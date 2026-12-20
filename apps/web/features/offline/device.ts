/** The offline queue's public names (brief 294). Kept apart from `index.ts` (which the root layout loads on every page) so the queue,
 *  its storage and its panels are only bundled where a screen uses them, and lazily where the page's first paint does not need them. */
export { dismissOffline, queueOffline, sendNow, useOfflineHandler, useOfflineQueue } from "./device-queue";
export { ConflictError, makeItem, queueSummary, type OfflineItem, type OfflineKind } from "./queue";
export { OfflineLine, WaitingPanel } from "./offline-status";
export { useSnapshot } from "./use-snapshot";
export { makeSnapshot, offlineLine } from "./snapshot";
export { kioskLevel, reconnectDelay, shouldReload, staleWords } from "./kiosk";
