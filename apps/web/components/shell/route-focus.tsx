"use client";
/**
 * Brief 272: when the page changes by link, the link that was used is gone and focus falls to nothing: a keyboard
 * user would start again from the top of the sidebar and a screen reader would say nothing. After a route change,
 * if focus has been lost, it moves to the page (<main>) so the next Tab is the first control in the new page.
 * Focus that is somewhere real (a field being typed in, a dialog) is left alone.
 */
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

export function RouteFocus() {
  const pathname = usePathname();
  const prev = useRef(pathname);
  const used = useRef(false);   // a redirect on arrival is not a navigation by the person: leave focus where the browser put it
  useEffect(() => {
    const mark = () => { used.current = true; };
    window.addEventListener("keydown", mark, true);
    window.addEventListener("pointerdown", mark, true);
    return () => { window.removeEventListener("keydown", mark, true); window.removeEventListener("pointerdown", mark, true); };
  }, []);
  useEffect(() => {
    if (prev.current === pathname) return;
    prev.current = pathname;
    if (!used.current) return;
    const id = window.requestAnimationFrame(() => {
      const a = document.activeElement;
      if (a && a !== document.body && a.isConnected && !a.closest("[hidden], [inert]") && a.getClientRects().length > 0) return;   // still on screen: leave it (a hidden, kept-alive page does not count)
      const main = document.getElementById("main");
      if (!main) return;
      if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
      main.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(id);
  }, [pathname]);
  return null;
}
