/** Hands the person's file to sign-up, only when they click "Keep this and invite my team". It stays in this browser's
 *  IndexedDB (never sent anywhere here); the import screen after sign-up picks it up with takeHandoff() and deletes it. */
const DB = "racklore-try", STORE = "handoff", KEY = "stop-log";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const req = fn(db.transaction(STORE, mode).objectStore(STORE));
    req.onsuccess = () => { db.close(); resolve(req.result); };
    req.onerror = () => { db.close(); reject(req.error); };
  });
}

export const SIGNUP_NEXT = "/import?from=try";
export const signupHref = `/login?next=${encodeURIComponent(SIGNUP_NEXT)}`;

export async function saveHandoff(file: File): Promise<void> { await tx("readwrite", (s) => s.put({ name: file.name, type: file.type, blob: file }, KEY)); }
/** The waiting file, once: it is deleted as it is read. Null when there is none. */
export async function takeHandoff(): Promise<File | null> {
  const v = await tx("readonly", (s) => s.get(KEY)) as { name: string; type: string; blob: Blob } | undefined;
  if (!v) return null;
  await tx("readwrite", (s) => s.delete(KEY));
  return new File([v.blob], v.name, { type: v.type });
}
