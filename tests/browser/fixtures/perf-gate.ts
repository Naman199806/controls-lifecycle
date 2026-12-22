/**
 * Brief 320 (the same rule as tests/perf/gate.py): a timing is the median of several runs. Over its limit by 20% or less
 * it is measured once more, both numbers are printed and the second decides. Further over, it fails at once. The limits
 * themselves do not change.
 */
const RUNS = 3;

export const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];

export async function medianOf(measure: () => Promise<number>, runs = RUNS) {
  const values: number[] = [];
  for (let i = 0; i < runs; i++) values.push(await measure());
  return median(values);
}

export const nearMiss = (value: number, limit: number) => value >= limit && value <= limit * 1.2;

/** The number to judge against `limit`: `first`, or a second measurement when `first` just misses it. */
export async function settle(label: string, first: number, limit: number, again: () => Promise<number>) {
  if (!nearMiss(first, limit)) return first;
  const retry = await again();
  console.log(`PERF ${label}: first ${Math.round(first)} ms, retry ${Math.round(retry)} ms (limit ${Math.round(limit)} ms)`);
  return retry;
}
