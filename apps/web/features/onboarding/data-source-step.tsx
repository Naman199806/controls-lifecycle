"use client";
/**
 * Onboarding step 4, "Add your first data": three cards (asset list, PLC project, OEM manual).
 * Each card says what file it needs and where to export it from. Racklore only reads these files;
 * nothing is written back to a CMMS, PLC or MES.
 */
import { useState } from "react";
import Link from "next/link";
import { Button, ButtonLink, Card, Field, Input, Select, Skeleton, cx } from "@/components/ui/primitives";
import { createMachine, listLines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { UploadView } from "@/features/ingest/upload-view";
import { Notice, UploadIcon } from "@/features/ingest/ui";
import { PlainError } from "@/features/signin/plain-error";
import { useSetupT } from "@/lib/i18n/setup";
import { plantMachines } from "./api";
import { assetImportHref, DATA_SOURCES, manualsHref, type DataSource, type DataSourceId } from "./logic";

export function DataSourceStep({ plantId, lineId, source, onSource, onImported, onReport }: {
  plantId: string | null;
  lineId: string | null;
  source: DataSourceId | null;
  onSource: (s: DataSourceId) => void;
  /** PLC upload finished inside the wizard. */
  onImported: (machineId: string | null) => void;
  /** Go to "Your first report". */
  onReport: () => void;
}) {
  const { t } = useSetupT();
  return (
    <div className="space-y-4">
      <Card className="px-4 py-4 sm:px-6 sm:py-5">
        <h2 className="text-base font-semibold text-ink">{t("setup.label_4")}</h2>
        <p className="mt-1 text-sm text-ink-muted">{t("setup.data_intro")}</p>
        <div role="radiogroup" aria-label={t("setup.data_choose")} className="mt-4 grid gap-2 md:grid-cols-3">
          {DATA_SOURCES.map((s) => (
            <SourceCard key={s.id} source={s} selected={source === s.id} onSelect={() => onSource(s.id)} />
          ))}
        </div>
        <p className="mt-3 text-xs text-ink-muted">
          {t("setup.phone_before")} <Link href={plantId && lineId ? `/capture?plant=${encodeURIComponent(plantId)}&line=${encodeURIComponent(lineId)}` : "/capture"} className="font-medium text-accent-strong underline underline-offset-2">{t("setup.phone_link")}</Link> {t("setup.phone_after")}
        </p>
      </Card>

      {source === "assets" && <AssetPanel plantId={plantId} onReport={onReport} />}
      {source === "plc" && (
        <div className="space-y-2">
          <UploadView
            embedded
            initialTarget={{ plantId: plantId ?? "", lineId: lineId ?? "", machineId: lineId ? "__new" : "" }}
            onImported={(o) => onImported(o.machine?.id ?? null)}
            doneAction={() => <Button variant="primary" className="h-10" onClick={onReport}>{t("setup.see_report")}</Button>}
          />
          <p className="text-xs text-ink-faint">{t("setup.upload_many_before")} <Link href="/upload" className="font-medium text-accent-strong underline underline-offset-2">{t("setup.upload_many_link")}</Link> {t("setup.upload_many_after")}</p>
        </div>
      )}
      {source === "manual" && <ManualPanel plantId={plantId} lineId={lineId} onReport={onReport} />}
    </div>
  );
}

function SourceCard({ source, selected, onSelect }: { source: DataSource; selected: boolean; onSelect: () => void }) {
  const { t } = useSetupT();
  return (
    <button
      type="button" role="radio" aria-checked={selected} onClick={onSelect}
      data-source={source.id}
      className={cx(
        "flex min-h-40 flex-col items-start gap-2 rounded-lg border px-3 py-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
        selected ? "border-accent bg-accent-soft" : "border-line-strong bg-surface hover:bg-surface-sunken",
      )}
    >
      <span className="flex items-center gap-2">
        <SourceIcon id={source.id} className={cx("size-5 shrink-0", selected ? "text-accent-strong" : "text-ink-muted")} />
        <span className="text-sm font-semibold text-ink">{t(`setup.src_${source.id}_title`)}</span>
      </span>
      <span className="text-xs text-ink-muted">{t(`setup.src_${source.id}_body`)}</span>
      <span className="mt-auto text-xs text-ink"><span className="font-medium">{t("setup.needs")}</span> {t(`setup.src_${source.id}_file`)}</span>
      <span className="text-xs text-ink-faint">{t("setup.from", { systems: source.exportFrom.map((e) => systemName(e.system, t)).join(", ") })}</span>
    </button>
  );
}

/** Program names are names; only "OEM documentation" is words. */
const systemName = (system: string, t: (k: string) => string) => (system === "OEM documentation" ? t("setup.oem_docs") : system);
const HOW: Record<string, string> = {
  "IBM Maximo": "maximo", "SAP PM": "sap", Fiix: "fiix", "Studio 5000": "studio", "TIA Portal": "tia", "GX Works2": "gx", "OEM documentation": "oem",
};

function ExportList({ source }: { source: DataSource }) {
  const { t } = useSetupT();
  return (
    <ul className="grid gap-2 sm:grid-cols-3" aria-label={t("setup.where", { title: t(`setup.src_${source.id}_title`) })}>
      {source.exportFrom.map((e) => (
        <li key={e.system} className="rounded-md border border-line px-3 py-2">
          <p className="text-sm font-semibold text-ink">{systemName(e.system, t)}</p>
          <p className="mt-0.5 text-xs text-ink-muted">{t(`setup.how_${HOW[e.system]}`)}</p>
        </li>
      ))}
    </ul>
  );
}

function ReportLink({ onReport }: { onReport: () => void }) {
  const { t } = useSetupT();
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:items-center sm:justify-between">
      <p className="text-xs text-ink-muted">{t("setup.come_back")}</p>
      <Button className="h-10" onClick={onReport}>{t("setup.imported")}</Button>
    </div>
  );
}

function AssetPanel({ plantId, onReport }: { plantId: string | null; onReport: () => void }) {
  const source = DATA_SOURCES[0];
  const { t } = useSetupT();
  return (
    <Card className="space-y-3 px-4 py-4 sm:px-6">
      <div>
        <h3 className="text-sm font-semibold text-ink">{t("setup.asset_title")}</h3>
        <p className="mt-1 text-sm text-ink-muted">{t("setup.asset_body")}{plantId ? ` ${t("setup.asset_selected")}` : ""}</p>
      </div>
      <ExportList source={source} />
      <ButtonLink href={assetImportHref(plantId)} variant="primary" className="h-11 w-full sm:w-auto">{t("setup.asset_open")}</ButtonLink>
      <ReportLink onReport={onReport} />
    </Card>
  );
}

const NEW = "__new";

function ManualPanel({ plantId, lineId, onReport }: { plantId: string | null; lineId: string | null; onReport: () => void }) {
  const source = DATA_SOURCES[2];
  const { t } = useSetupT();
  const machines = useLoad(async () => (plantId ? plantMachines(plantId) : []), [plantId]);
  const lines = useLoad(async () => (plantId ? listLines(plantId) : []), [plantId]);
  const [choice, setChoice] = useState<string>("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<string | null>(null);

  const list = machines.data ?? [];
  const picked = choice || (list.length ? list[0].id : NEW);
  const targetLine = lineId ?? lines.data?.[0]?.id ?? null;
  const machineId = created ?? (picked !== NEW ? picked : null);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!targetLine || !name.trim()) return;
    setBusy(true); setError(null);
    try {
      const m = await createMachine(targetLine, { name: name.trim() });
      setCreated(m.id); setChoice(m.id); machines.reload();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <Card className="space-y-3 px-4 py-4 sm:px-6">
      <div>
        <h3 className="text-sm font-semibold text-ink">{t("setup.manual_title")}</h3>
        <p className="mt-1 text-sm text-ink-muted">{t("setup.manual_body")}</p>
      </div>
      <ExportList source={source} />
      {!plantId ? (
        <Notice tone="neutral">{t("setup.manual_no_plant")}</Notice>
      ) : machines.error != null ? (
        <PlainError error={machines.error} />
      ) : machines.data == null ? (
        <Skeleton className="h-10 w-full" />
      ) : (
        <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
          <Field label={t("setup.machine")}>
            <Select value={created ?? picked} onChange={(e) => { setChoice(e.target.value); setCreated(null); }} disabled={busy}>
              {list.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              <option value={NEW}>{t("setup.new_machine")}</option>
            </Select>
          </Field>
          {!created && picked === NEW && (
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <Field label={t("setup.new_machine_name")}>
                  <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Palletizer 2" />
                </Field>
              </div>
              <Button type="submit" className="shrink-0" disabled={busy || !name.trim() || !targetLine}>{t(busy ? "setup.creating" : "setup.create_machine")}</Button>
            </div>
          )}
        </form>
      )}
      {error != null && <PlainError error={error} />}
      {machineId && (
        <ButtonLink href={manualsHref(machineId)} variant="primary" className="h-11 w-full sm:w-auto">{t("setup.manuals_open")}</ButtonLink>
      )}
      <ReportLink onReport={onReport} />
    </Card>
  );
}

function SourceIcon({ id, className }: { id: DataSourceId; className?: string }) {
  if (id === "plc") return <UploadIcon className={className} />;
  if (id === "assets") {
    return (
      <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
        <path d="M4 5h16M4 10h16M4 15h16M4 20h10" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
      <path d="M6 3h9l4 4v14H6z M15 3v4h4 M9 12h7M9 16h7" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
