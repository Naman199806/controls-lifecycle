"use client";
/** /migrate (brief 105): move a plant from its current tools to Racklore, safely. Read only, in parallel, nothing lost. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, EmptyState, PageHeader, Table, Td, Th } from "@/components/ui/primitives";
import { listProjects, listSources } from "@/features/migration/center-api";
import { NewProject } from "@/features/migration/new-project";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

const PHASE_LABEL: Record<string, string> = {
  discover: "Discover", line_pilot: "Line pilot", parallel_run: "Parallel run", expand: "Expand lines", cutover: "Cut-over",
};

export default function MigratePage() {
  const projects = useLoad(listProjects, []);
  const sources = useLoad(listSources, []);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader title="Migration center"
        description="Bring your CMMS, spreadsheets, SQL reports, MES, historian, PLC projects and manuals into Racklore. Read only, run in parallel with what you have today, start with one line. Nothing is written back or deleted."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <Card>
        <CardHeader title="Projects" subtitle="Phases: discover, line pilot, parallel run, expand lines, optional cut-over" />
        {projects.error != null ? <div className="p-4"><ErrorNotice error={projects.error} /></div>
          : !projects.data ? <div className="p-4"><SkeletonRows rows={3} label="Loading projects" /></div>
          : projects.data.length === 0
            ? <div className="p-4"><EmptyState title="No migration yet" body="Pick where your data lives today below and start with one line." /></div>
            : (
              <Table>
                <thead><tr><Th>Project</Th><Th className="hidden md:table-cell">Source</Th><Th className="hidden md:table-cell">Scope</Th><Th>Phase</Th></tr></thead>
                <tbody>
                  {projects.data.map((p) => (
                    <tr key={p.id}>
                      <Td><Link className="font-medium text-ink underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        href={`/migrate/${encodeURIComponent(p.id)}`}>{p.name}</Link>
                        <span className="block text-xs text-ink-muted md:hidden">{p.source_label}</span></Td>
                      <Td className="hidden md:table-cell">{p.source_label}</Td>
                      <Td className="hidden md:table-cell">{p.scope === "line" ? "One line" : "Plant"}</Td>
                      <Td><Badge tone={p.phase === "parallel_run" ? "accent" : "neutral"}>{PHASE_LABEL[p.phase] ?? p.phase}</Badge></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            )}
      </Card>
      {sources.error != null ? <ErrorNotice error={sources.error} />
        : !sources.data ? <SkeletonRows rows={6} label="Loading sources" />
        : <NewProject sources={sources.data} />}
    </div>
  );
}
