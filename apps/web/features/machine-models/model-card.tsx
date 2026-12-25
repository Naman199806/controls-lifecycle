"use client";
/**
 * Machine › 3D model (brief 318): upload a STEP or IGES file, see it converting, ready or failed with the reason,
 * preview it, stand it up and turn it to face the right way, replace or remove it. Shown to people who may edit machines (the page's
 * access, brief 230; the server checks every write). The file is only read; nothing is sent to the machine.
 */
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { ConfirmDialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Skeleton, cx } from "@/components/ui/primitives";
import { accessForPath } from "@/features/access/logic";
import { useAccessView } from "@/features/access/store";
import { API_CONFIGURED } from "@/lib/api";
import { jobState, listModels, previewGlb, removeModel, tipModel, turnModel, uploadModel } from "./api";
import { cardState, fileProblem, MODEL_ACCEPT, nextTurn, sizeText, type CardState, type MachineModel } from "./card";
import { ModelPreview } from "./model-preview";
import { ShapeField } from "./shape-field";
import { Needs } from "@/features/write-access/needs";
import { useHandoff } from "@/features/add-files/use-handoff";

const POLL_MS = API_CONFIGURED ? 3000 : 1000;
const BADGE: Record<CardState["state"], { tone: "neutral" | "info" | "success" | "danger"; word: string }> = {
  none: { tone: "neutral", word: "No model" }, converting: { tone: "info", word: "Converting" },
  ready: { tone: "success", word: "Ready" }, failed: { tone: "danger", word: "Failed" },
};

export function ModelCard({ machineId, machineName }: { machineId: string; machineName: string }) {
  const access = useAccessView();
  const pathname = usePathname() ?? "";
  if (access && accessForPath(pathname, access)?.access === "read-only") return null;
  return <Panel key={machineId} machineId={machineId} machineName={machineName} />;
}

interface Loaded { model: MachineModel | null; job: string | null }

function Panel({ machineId, machineName }: { machineId: string; machineName: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [preview, setPreview] = useState<{ built: string; data: ArrayBuffer } | null>(null);
  const [asking, setAsking] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const root = useRef<HTMLElement>(null);

  // Asked again while a conversion is running.
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    (async () => {
      try {
        const model = (await listModels()).find((m) => m.machine_id === machineId) ?? null;
        const job = model?.state === "queued" && model.job_id ? await jobState(model.job_id) : null;
        if (!live) return;
        setLoaded({ model, job });
        if (cardState(model, job).state === "converting") timer = setTimeout(() => setTick((t) => t + 1), POLL_MS);
      } catch (e) {
        if (live) setError(e);
      }
    })();
    return () => { live = false; clearTimeout(timer); };
  }, [machineId, tick]);

  // A link from the line's list lands here after the page has drawn.
  const ready = loaded != null;
  useEffect(() => { if (ready && window.location.hash === "#model-3d") root.current?.scrollIntoView(); }, [ready]);

  const act = async (what: string, run: () => Promise<void>) => {
    setBusy(what);
    setError(null);
    try {
      await run();
      setTick((t) => t + 1);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  const take = (file: File) => {
    const wrong = fileProblem(file);
    setProblem(wrong);
    if (!wrong) void act("upload", () => uploadModel(machineId, file));
  };
  const chosen = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) take(file);
  };
  useHandoff("machine_model", take, loaded != null);

  const model = loaded?.model ?? null;
  const card = cardState(model, loaded?.job);
  const shown = card.preview && preview && preview.built === (model?.built_at ?? "") ? preview.data : null;
  const open = () => act("preview", async () => setPreview({ built: model!.built_at ?? "", data: await previewGlb(model!) }));
  const turn = (way: 1 | -1) => act("turn", async () => {
    const deg = nextTurn(model!.turn_deg, way);
    await turnModel(machineId, deg);
    setLoaded({ model: { ...model!, turn_deg: deg }, job: loaded!.job });
  });

  const tip = (axis: "x" | "z") => act("tip", async () => {
    const x = axis === "x" ? nextTurn(model!.tip_x_deg ?? 0, 1) : (model!.tip_x_deg ?? 0);
    const z = axis === "z" ? nextTurn(model!.tip_z_deg ?? 0, 1) : (model!.tip_z_deg ?? 0);
    await tipModel(machineId, x, z);
    setLoaded({ model: { ...model!, tip_x_deg: x, tip_z_deg: z }, job: loaded!.job });
  });

  return (
    <Card ref={root} id="model-3d" aria-labelledby="model-3d-h" data-model-card data-state={loaded ? card.state : undefined} className="mb-5 scroll-mt-20 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="model-3d-h" className="text-sm font-semibold text-ink">3D model</h2>
        {loaded && <Badge tone={BADGE[card.state].tone}>{BADGE[card.state].word}</Badge>}
        {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
      </div>
      {!loaded ? (error == null && <Skeleton className="mt-2 h-10" />) : (
        <>
          <p role="status" className={cx("mt-1 text-sm", card.state === "failed" ? "text-danger" : "text-ink-muted")}>
            {card.state === "none" && "No model yet: the line's 3D view draws this machine as the shape below. Upload a STEP or IGES file, up to 25 MB."}
            {card.state === "converting" && `Converting ${model!.file_name}. This can take a few minutes; you can leave the page.${card.preview ? " The earlier model is shown until the new one is ready." : ""}`}
            {card.state === "failed" && `${model!.file_name} was not converted. ${card.reason}${card.preview ? " The earlier model is still shown." : ""}`}
            {card.state === "ready" && [model!.file_name, sizeText(model!.size_mm, model!.tip_x_deg, model!.tip_z_deg)].filter(Boolean).join(" · ")}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <input ref={input} type="file" accept={MODEL_ACCEPT} className="sr-only" tabIndex={-1} aria-label={`3D model file for ${machineName}`} onChange={chosen} />
            <Needs action="plant_settings.lines" hide><Button size="sm" data-write disabled={busy != null} onClick={() => input.current?.click()}>
              {busy === "upload" ? "Uploading…" : model ? "Replace file" : "Upload STEP or IGES"}
            </Button></Needs>
            {card.preview && !shown && <Button size="sm" disabled={busy != null} onClick={() => void open()}>{busy === "preview" ? "Loading…" : "Preview and turn"}</Button>}
            {model && <Needs action="plant_settings.lines" hide><Button size="sm" variant="ghost" data-write disabled={busy != null} onClick={() => setAsking(true)}>Remove model</Button></Needs>}
          </div>
        </>
      )}
      {loaded && <ShapeField machineId={machineId} name={machineName} modelled={card.preview} />}
      {problem && <p role="alert" className="mt-2 text-sm text-danger">{problem}</p>}
      {error != null && <ErrorNotice error={error} className="mt-2" />}
      {shown && model && (
        <div className="mt-3">
          <ModelPreview data={shown} turnDeg={model.turn_deg} tipX={model.tip_x_deg ?? 0} tipZ={model.tip_z_deg ?? 0} label={`3D model of ${machineName}`} />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Needs action="plant_settings.lines"><Button size="sm" data-write disabled={busy != null} onClick={() => void turn(-1)}>Turn left</Button>
            <Button size="sm" data-write disabled={busy != null} onClick={() => void turn(1)}>Turn right</Button>
            <Button size="sm" data-write disabled={busy != null} onClick={() => void tip("x")}>Tip forward</Button>
            <Button size="sm" data-write disabled={busy != null} onClick={() => void tip("z")}>Tip sideways</Button></Needs>
            <p className="text-xs text-ink-muted">The arrow points to the front: the bottom edge of the floor plan. Lying on its side? Tip it until it stands. Turns and tips are saved.</p>
          </div>
        </div>
      )}
      <ConfirmDialog open={asking} onOpenChange={setAsking} danger title="Remove this 3D model?"
        description={`${machineName} goes back to its shape in the line's 3D view. You can upload a file again.`}
        confirmLabel="Remove model" onConfirm={() => void act("remove", async () => { await removeModel(machineId); setPreview(null); })} />
    </Card>
  );
}
