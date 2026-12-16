"use client";
/** The reporting tree (brief 223). Drag a card onto another to change who it reports to; the whole subtree comes along.
 *  The same move is in the editor's "Reports to" list, for keyboards and phones. */
import { useState } from "react";
import { Badge, Button, cx } from "@/components/ui/primitives";
import { buildTree, personName, type Node } from "./logic";
import type { Department, PositionView } from "./types";

type Props = {
  positions: PositionView[]; departments: Department[]; canEdit: boolean;
  onOpen: (p: PositionView) => void; onMove: (id: string, reportsTo: string | null) => void;
};

export function OrgTree({ positions, departments, canEdit, onOpen, onMove }: Props) {
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const dept = new Map(departments.map((d) => [d.id, d]));

  const drop = (target: string | null) => {
    if (dragged && dragged !== target) onMove(dragged, target);
    setDragged(null); setOver(null);
  };
  const dropProps = (target: string) => (canEdit ? {
    onDragOver: (e: React.DragEvent) => { e.preventDefault(); setOver(target); },
    onDragLeave: () => setOver(null),
    onDrop: (e: React.DragEvent) => { e.preventDefault(); drop(target === "top" ? null : target); },
  } : {});

  const branch = ({ position: p, children }: Node) => {
    const d = p.department_id ? dept.get(p.department_id) : undefined;
    const shut = closed.has(p.id);
    return (
      <li key={p.id} role="treeitem" aria-expanded={children.length ? !shut : undefined} aria-selected={false}>
        <div data-position={p.id} draggable={canEdit} {...dropProps(p.id)}
          onDragStart={(e) => { e.dataTransfer.setData("text/plain", p.id); setDragged(p.id); }}
          onDragEnd={() => { setDragged(null); setOver(null); }}
          className={cx("flex flex-wrap items-center gap-2 rounded-md border bg-surface px-2 py-1.5",
            over === p.id ? "border-accent bg-accent-soft" : "border-line", canEdit && "cursor-grab")}>
          {children.length ? (
            <Button size="sm" variant="ghost" aria-label={`${shut ? "Show" : "Hide"} reports of ${personName(p)}`}
              onClick={() => setClosed((s) => { const n = new Set(s); if (!n.delete(p.id)) n.add(p.id); return n; })}>
              {shut ? "▸" : "▾"} {children.length}
            </Button>
          ) : null}
          <button type="button" onClick={() => onOpen(p)} className="min-h-9 min-w-0 flex-1 basis-48 text-left">
            <span className={cx("block text-sm font-medium", p.user_id ? "text-ink" : "text-danger")}>{personName(p)}</span>
            <span className="block text-xs text-ink-muted">{p.title}</span>
          </button>
          {d && !d.hidden && <Badge tone="info">{d.name}</Badge>}
          {p.dotted_lines.length > 0 && <Badge>{`Dotted: ${p.dotted_lines.map((l) => l.label).join(", ")}`}</Badge>}
        </div>
        {children.length > 0 && !shut && (
          <ul role="group" className="ml-3 mt-1 space-y-1 border-l border-line pl-2 md:ml-5 md:pl-3">{children.map(branch)}</ul>
        )}
      </li>
    );
  };

  return (
    <div className="space-y-2">
      {canEdit && (
        <div data-testid="drop-top" {...dropProps("top")}
          className={cx("rounded-md border border-dashed px-3 py-2 text-xs text-ink-muted", over === "top" ? "border-accent bg-accent-soft" : "border-line-strong")}>
          Drag a person onto their new manager, or here to put them at the top.
        </div>
      )}
      <ul role="tree" aria-label="Reporting lines" className="space-y-1">{buildTree(positions).map(branch)}</ul>
    </div>
  );
}
