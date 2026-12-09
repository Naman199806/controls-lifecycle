"use client";
/** Scan a machine's QR label with the camera (where the browser can read QR codes), or type the code printed
 *  under it. The phone's own camera app also works: the label opens /floor/t/<token> directly. */
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n/use-locale";
import { tokenFromScan } from "./logic";
import { BigButton } from "./ui";

interface Detector { detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]> }
type DetectorCtor = new (o: { formats: string[] }) => Detector;

function detectorCtor(): DetectorCtor | null {
  if (typeof window === "undefined") return null;
  return (window as unknown as { BarcodeDetector?: DetectorCtor }).BarcodeDetector ?? null;
}

export function Scanner({ onToken }: { onToken: (token: string) => void }) {
  const { t } = useT();
  const [on, setOn] = useState(false);
  const [errorKey, setErrorKey] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const video = useRef<HTMLVideoElement>(null);
  const [canScan, setCanScan] = useState(false);

  useEffect(() => {
    // Browser capabilities are only known after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setCanScan(!!detectorCtor() && !!navigator.mediaDevices?.getUserMedia);
  }, []);

  useEffect(() => {
    if (!on) return;
    let stream: MediaStream | null = null;
    let timer = 0;
    let live = true;
    const Ctor = detectorCtor();
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        if (!live || !video.current || !Ctor) return;
        video.current.srcObject = stream;
        await video.current.play();
        const det = new Ctor({ formats: ["qr_code"] });
        const tick = async () => {
          if (!live || !video.current) return;
          const found = await det.detect(video.current).catch(() => []);
          const tok = found.map((f) => tokenFromScan(f.rawValue)).find(Boolean);
          if (tok) { setOn(false); onToken(tok); return; }
          timer = window.setTimeout(tick, 250);
        };
        void tick();
      } catch {
        setErrorKey("floor.camera_unavailable");
        setOn(false);
      }
    })();
    return () => { live = false; window.clearTimeout(timer); stream?.getTracks().forEach((t) => t.stop()); };
  }, [on, onToken]);

  const submit = () => {
    const tok = tokenFromScan(code);
    if (!tok) { setErrorKey("floor.bad_code"); return; }
    setErrorKey(null);
    onToken(tok);
  };

  return (
    <div className="space-y-3">
      {canScan ? (
        on ? (
          <div className="space-y-2">
            <video ref={video} muted playsInline className="aspect-video w-full rounded-lg border-2 border-ink/60 bg-ink object-cover" aria-label={t("floor.camera_aria")} />
            <BigButton onClick={() => setOn(false)} className="w-full">{t("floor.scan_stop")}</BigButton>
          </div>
        ) : <BigButton tone="primary" onClick={() => setOn(true)} className="min-h-20 w-full text-xl">{t("floor.scan_btn")}</BigButton>
      ) : (
        <p className="rounded-lg border-2 border-ink/40 bg-surface px-3 py-2 text-base text-ink">
          {t("floor.scan_hint")}
        </p>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder={t("floor.code_placeholder")} aria-label={t("floor.code_placeholder")}
          autoCapitalize="off" autoCorrect="off" spellCheck={false}
          className="min-h-12 w-full rounded-lg border-2 border-ink/60 bg-surface px-3 font-mono text-base text-ink focus:border-accent focus:outline-none" />
        <BigButton type="submit">{t("floor.open")}</BigButton>
      </form>
      {errorKey && <p role="alert" className="text-base font-semibold text-danger">{t(errorKey)}</p>}
    </div>
  );
}
