"use client";
/**
 * The papercut button's dialog and its Alt+Shift+? shortcut (brief 264). Mount <PapercutHost /> once in the shell; open it
 * with openPapercut() from any menu item or button. One line of text; the page and role are filled in; a screenshot
 * of the app area is taken when the dialog opens (inputs masked, none on customer-data pages) and can be removed
 * before sending. Nothing here writes to a plant system.
 */
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { isTypingTarget } from "@/components/shell/nav-items";
import { FormField } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Dialog } from "@/components/ui/dialog";
import { Button, cx } from "@/components/ui/primitives";
import { ROLE_LABEL, useRole } from "@/features/roles";
import { flagPapercut } from "./api";
import { canScreenshot, isShortcut, MAX_TEXT, oneLine, SENT, validateText } from "./logic";
import { closePapercut, openPapercut, useHostOwner, usePapercutOpen } from "./papercut-state";
import { captureAppArea } from "./screenshot";

const FIELD = "min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-base text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:text-sm";

export function PapercutHost() {
  const mine = useHostOwner();
  const open = usePapercutOpen();
  const [sent, setSent] = useState(false);
  // The picture is taken before the dialog draws, so the dialog is never in it.
  const [shot, setShot] = useState<string | null>(null);
  const [taking, setTaking] = useState(false);
  const pathname = usePathname();
  const pathRef = useRef(pathname);
  useEffect(() => { pathRef.current = pathname; });

  useEffect(() => {
    if (!mine) return;
    const onKey = (e: KeyboardEvent) => {
      const dialogOpen = !!document.querySelector('[role="dialog"]:not([inert])');
      if (!isShortcut(e, isTypingTarget(document.activeElement as HTMLElement | null), dialogOpen)) return;
      e.preventDefault();
      setSent(false);
      openPapercut();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [mine]);

  // Anything (a menu item) can call openPapercut(); the picture is taken here, once, when it opens.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (!mine || !open || wasOpen.current) { wasOpen.current = open; return; }
    wasOpen.current = true;
    setShot(null);
    if (!canScreenshot(pathRef.current)) return;
    setTaking(true);
    let live = true;
    captureAppArea(pathRef.current).then((s) => { if (live) { setShot(s); setTaking(false); } });
    return () => { live = false; };
  }, [mine, open]);

  if (!mine) return null;
  return (
    <>
      {open && <PapercutDialog pathname={pathname} shot={shot} taking={taking} onDropShot={() => setShot(null)}
        onSent={() => setSent(true)} onClose={closePapercut} />}
      <div data-shell-chrome aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-20 z-50 flex justify-center px-4 md:bottom-6">
        {sent && !open && <SentNotice onDone={() => setSent(false)} />}
      </div>
    </>
  );
}

function SentNotice({ onDone }: { onDone: () => void }) {
  useEffect(() => { const t = setTimeout(onDone, 5000); return () => clearTimeout(t); }, [onDone]);
  return <p role="status" data-testid="papercut-sent" className="pointer-events-auto rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink shadow-pop">{SENT}</p>;
}

function PapercutDialog({ pathname, shot, taking, onDropShot, onSent, onClose }: {
  pathname: string; shot: string | null; taking: boolean; onDropShot: () => void; onSent: () => void; onClose: () => void;
}) {
  const { role } = useRole();
  const roleName = role ? ROLE_LABEL[role] : "Not set";
  const [text, setText] = useState("");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const problem = validateText(text);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (problem) return;
    setBusy(true); setError(null);
    try {
      await flagPapercut({ text: oneLine(text), page: pathname, role: roleName, screenshot: shot });
      onSent();
      onClose();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }} dirty={!!text.trim() && !busy} title="Flag a papercut"
      description="Something small that keeps getting in your way? One line is enough.">
      <form className="space-y-4" onSubmit={send} data-testid="papercut-form">
        <FormField id="papercut-text" label="What got in the way?" required error={touched ? problem : null}
          hint={`One line, ${MAX_TEXT} characters at most.`}>
          <textarea id="papercut-text" rows={2} maxLength={MAX_TEXT} autoFocus value={text} className={cx(FIELD)}
            onChange={(e) => setText(e.target.value)} onBlur={() => setTouched(true)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); (e.currentTarget.form as HTMLFormElement).requestSubmit(); } }} />
        </FormField>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-ink-muted">
          <dt>Page</dt><dd data-testid="papercut-page" className="font-mono text-ink">{pathname}</dd>
          <dt>Your role</dt><dd data-testid="papercut-role" className="text-ink">{roleName}</dd>
        </dl>
        <div className="text-xs text-ink-muted" data-testid="papercut-shot-state">
          {taking ? "Taking a picture of this page…" : shot ? (
            <span className="flex flex-wrap items-center gap-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={shot} alt="Screenshot that will be sent" className="h-16 w-auto rounded border border-line" />
              <span>A picture of this page goes with it. Anything typed in a box is hidden.</span>
              <button type="button" onClick={onDropShot} className="rounded underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">Don&apos;t send the picture</button>
            </span>
          ) : "No picture will be sent."}
        </div>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy}>{busy ? "Sending…" : "Send"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
