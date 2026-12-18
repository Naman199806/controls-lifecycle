/** Undo over confirm: act now, keep a 10-second way back (brief 252). Pure queue, so it is testable without React. */
export const UNDO_MS = 10_000;
export interface UndoItem { id: number; message: string; undo: () => Promise<void>; expiresAt: number; failed?: string }

export class UndoQueue {
  private seq = 0;
  items: UndoItem[] = [];
  constructor(private now: () => number = Date.now) {}
  push(message: string, undo: () => Promise<void>): UndoItem {
    const item = { id: ++this.seq, message, undo, expiresAt: this.now() + UNDO_MS };
    this.items = [...this.items, item];
    return item;
  }
  expire(): void { this.items = this.items.filter((i) => i.expiresAt > this.now()); }
  dismiss(id: number): void { this.items = this.items.filter((i) => i.id !== id); }
  /** Runs the reversal on the server. A failure keeps the toast, with the reason, so the person can retry. */
  async run(id: number): Promise<boolean> {
    const item = this.items.find((i) => i.id === id);
    if (!item) return false;
    try { await item.undo(); this.dismiss(id); return true; }
    catch (e) { item.failed = e instanceof Error ? e.message : "Could not undo."; this.items = [...this.items]; return false; }
  }
}
