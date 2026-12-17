"use client";
/**
 * Home for an engineer or line owner with a home line: the line cockpit (brief 123) rendered at "/", so Home stays
 * Home in the nav instead of jumping to Lines. "Open the line" goes to the full line page with its tabs.
 */
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, PageHeader } from "@/components/ui/primitives";
import { LineCockpit } from "@/features/cockpit/cockpit";
import { getLine, getPlant } from "@/features/plants/api";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useLoad } from "@/features/plants/use-load";

export function EngineerHome({ lineId }: { lineId: string }) {
  const ctx = useLoad(async () => {
    const line = await getLine(lineId);
    return { line, plant: await getPlant(line.plant_id) };
  }, [lineId]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <PageSkeleton shape="detail" label="Opening your line" heading />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow={plant.name} title={`Home · ${line.name}`}
        description="Your line today: how it is doing, what it is losing and what to do first."
        actions={<ButtonLink href={`/lines/${encodeURIComponent(line.id)}`}>Open the line</ButtonLink>} />
      <LineCockpit lineId={line.id} />
    </div>
  );
}
