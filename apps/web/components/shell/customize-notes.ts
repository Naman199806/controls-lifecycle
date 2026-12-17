// Brief 245: tiny, so the sidebar can show these notes without loading the customize panel.
import { MAX_PINS } from "@/features/sidebar-prefs/logic";

export const hiddenNote = (n: number) => `${n} pinned ${n === 1 ? "page is" : "pages are"} hidden: your role can't open ${n === 1 ? "it" : "them"}.`;
export const overflowNote = (n: number) => `${n} pinned ${n === 1 ? "page is" : "pages are"} not shown: only ${MAX_PINS} fit.`;
