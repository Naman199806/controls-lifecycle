/**
 * Brief 239: which loads can be asked again. `useLoad` notes how to repeat a failed read; ErrorNotice then shows
 * "Try again". Writes are never noted, so nothing is ever sent twice.
 */
const retries = new WeakMap<object, () => void>();

export function noteRetry(error: unknown, again: () => void): void {
  if (error && typeof error === "object") retries.set(error, again);
}

export const retryFor = (error: unknown): (() => void) | undefined =>
  error && typeof error === "object" ? retries.get(error) : undefined;
