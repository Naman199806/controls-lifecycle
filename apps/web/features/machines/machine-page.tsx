"use client";
/**
 * Frame for small machine hub pages (brief 103): loads the machine, renders the standard header (title, one-line
 * description, one primary action) and the machine sections, then the page body.
 */
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageQuestion } from "@/components/ui/page-parts";
import { getLine, getMachine } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Machine } from "@/lib/types";
import { MachineTabs } from "./machine-tabs";

export function MachinePage({ title, description, action, children }: {
  title: string;
  description: string;
  action?: (m: Machine) => ReactNode;
  children: (ctx: { machine: Machine; line: Line }) => ReactNode;
}) {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const machine = await getMachine(id);
    return { machine, line: await getLine(machine.line_id) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={5} label="Loading machine" />;
  const { machine, line } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageQuestion context={<>{line.name} › {machine.name}</>} question={title} note={description} action={action?.(machine)} />
      <MachineTabs machineId={machine.id} lineId={line.id} />
      {children({ machine, line })}
    </div>
  );
}
