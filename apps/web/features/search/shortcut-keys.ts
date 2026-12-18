/** The shortcut list and key decoding (pure, unit-tested). The handlers live in ./shortcuts.tsx. */
export const SHORTCUTS: { keys: string; does: string }[] = [
  { keys: "Ctrl K", does: "Search machines, lines, parts, fault codes, alarms, work orders and pages" },
  { keys: "Ctrl K, ?", does: "In search: list these shortcuts. Type “ticket L3 conveyor jam” to start a ticket with the line and title filled in" },
  { keys: "g then h", does: "Go home" },
  { keys: "g then l", does: "Go to my line" },
  { keys: "g then w", does: "Go to my work" },
  { keys: "c", does: "New ticket" },
  { keys: "/", does: "Search in the list on this page" },
  { keys: "?", does: "Show this sheet" },
  { keys: "Esc", does: "Close a window or search" },
];

export type ShortcutAction = "help" | "list-search" | "home" | "line" | "work";

/** `pendingG` is true when "g" was the previous key (within a second). Returns the action, or null. */
export function shortcutFor(key: string, pendingG: boolean): ShortcutAction | null {
  if (pendingG) {
    if (key === "h") return "home";
    if (key === "l") return "line";
    if (key === "w") return "work";
    return null;
  }
  if (key === "?") return "help";
  if (key === "/") return "list-search";
  return null;
}

