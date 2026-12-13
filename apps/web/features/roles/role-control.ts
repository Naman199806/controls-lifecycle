/** The sidebar's Role control (brief 183): the one place a role is switched. Home's "Change role" link focuses it. */
export const ROLE_CONTROL_ID = "role-control";

/** Focuses the visible Role control (desktop sidebar); false when it is not on screen (the phone drawer is shut). */
export function focusRoleControl(): boolean {
  const els = Array.from(document.querySelectorAll<HTMLElement>(`[data-role-control]`));
  const el = els.find((e) => e.offsetParent !== null && !e.closest("[inert]"));
  if (!el) return false;
  el.focus();
  return true;
}
