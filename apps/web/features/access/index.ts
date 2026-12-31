/** Access by role and department (brief 230). */
export { canOpen, useAccessView, useCanOpen } from "./store";
export { PageGuard } from "./page-guard";
export { accessForPath, pageForPath, type Access, type AccessView } from "./logic";
export { MayRead, NotForYou, useMayRead } from "./may-read";
