"use client";
/**
 * Brief 353: print, or save as PDF, at a true scale, with a scale bar and the date. A guessed size stays marked "guess"
 * and a drawing that is not published says "draft". The sheet is only there for the printer; nothing else prints.
 */
import { useState } from "react";
import { createPortal } from "react-dom";
import { Dialog } from "@/components/ui/dialog";
import { Button, Field, Select } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { nameOf } from "./compare";
import { centre } from "./logic";
import { TAP } from "./panel";
import { PAPERS, scaleBar, scaleFor, type PaperKey } from "./print-scale";
import { guesses, guessText } from "./sizes";
import type { Drawing, Item } from "./types";
import type { Unit } from "./units";

const points = (i: Item) => i.footprint.map((p) => p.join(",")).join(" ");
/** Lettering height on paper, mm. */
const LETTER = 2.5;

function Sheet({ drawing, title, draft, paper, unit, date }: { drawing: Drawing; title: string; draft: boolean; paper: PaperKey; unit: Unit; date: string }) {
  const size = PAPERS[paper], scale = scaleFor(drawing.width_mm, drawing.depth_mm, size), bar = scaleBar(scale, unit);
  const guessed = new Set(guesses(drawing).map((i) => i.id));
  const belts = new Set(drawing.links.flatMap((l) => (l.belt ? [l.belt.item_id] : [])));
  const order = [...drawing.items].sort((a, b) => a.z - b.z);
  return (
    <div className="print-sheet" data-scale={scale}>
      <style>{`@media screen { .print-sheet { display: none } } @media print { @page { size: ${size.css}; margin: 10mm } html, body { background: #fff !important } body > *:not(.print-sheet) { display: none !important } .print-sheet { color: #000 } .print-sheet * { print-color-adjust: exact; -webkit-print-color-adjust: exact } }`}</style>
      <div style={{ width: `${size.w}mm` }}>
        <p style={{ fontSize: "4.5mm", fontWeight: 700 }}>{title}{draft ? " · DRAFT, not published" : ""}</p>
        <p style={{ fontSize: "3mm" }}>
          Printed {date} · Scale 1:{scale} on {size.name} at 100 % (actual size){guessed.size ? ` · ${guessText(guessed.size)}` : ""}{API_CONFIGURED ? "" : " · Sample data"}
        </p>
        <svg data-testid="print-drawing" width={`${drawing.width_mm / scale}mm`} height={`${drawing.depth_mm / scale}mm`} viewBox={`0 0 ${drawing.width_mm} ${drawing.depth_mm}`} style={{ marginTop: "2mm", overflow: "visible" }}>
          <rect x={0} y={0} width={drawing.width_mm} height={drawing.depth_mm} fill="none" stroke="currentColor" strokeWidth={0.3 * scale} />
          {order.filter((i) => i.kind !== "label").map((i) => (
            <polygon key={i.id} points={points(i)} data-guess={guessed.has(i.id) || undefined} stroke="currentColor"
              strokeWidth={(i.kind === "machine" ? 0.35 : 0.2) * scale} strokeDasharray={guessed.has(i.id) || i.kind === "zone" ? `${1.5 * scale} ${scale}` : undefined}
              fill={i.kind === "wall" || belts.has(i.id) || i.kind === "conveyor" ? "currentColor" : "none"} fillOpacity={i.kind === "wall" ? 0.6 : 0.18} />
          ))}
          {order.filter((i) => (i.kind === "machine" || i.kind === "label" || i.part) && !belts.has(i.id)).map((i) => {
            const [x, y] = centre(i.footprint);
            return (
              <text key={i.id} x={x} y={y} fontSize={LETTER * scale} textAnchor="middle" fill="currentColor">
                <tspan x={x}>{nameOf(i)}</tspan>
                {guessed.has(i.id) && <tspan x={x} dy={LETTER * 1.2 * scale}>(guess)</tspan>}
              </text>
            );
          })}
        </svg>
        <svg data-testid="scale-bar" width={`${bar.paper_mm + 20}mm`} height="9mm" viewBox={`0 0 ${bar.paper_mm + 20} 9`} style={{ marginTop: "3mm", overflow: "visible" }}>
          <rect x={0} y={1} width={bar.paper_mm / 2} height={2} fill="currentColor" />
          <rect x={0} y={1} width={bar.paper_mm} height={2} fill="none" stroke="currentColor" strokeWidth={0.2} />
          <text x={0} y={7} fontSize={3} fill="currentColor">0</text>
          <text x={bar.paper_mm} y={7} fontSize={3} textAnchor="middle" fill="currentColor">{bar.label}</text>
        </svg>
      </div>
    </div>
  );
}

export default function PrintView({ drawing, title, draft, unit, onClose }: { drawing: Drawing; title: string; draft: boolean; unit: Unit; onClose: () => void }) {
  const [paper, setPaper] = useState<PaperKey>("a4");
  const [date] = useState(() => new Date().toLocaleDateString(undefined, { dateStyle: "long" }));
  const scale = scaleFor(drawing.width_mm, drawing.depth_mm, PAPERS[paper]);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }} title="Print or save as PDF"
      description={`The floor is drawn at 1:${scale}, with a scale bar and today's date. In the print window keep the size at 100 %.`}>
      <div className="space-y-3">
        <Field label="Paper">
          <Select className={TAP} value={paper} onChange={(e) => setPaper(e.target.value as PaperKey)}>
            {Object.entries(PAPERS).map(([key, p]) => <option key={key} value={key}>{p.name}</option>)}
          </Select>
        </Field>
        <p className="text-sm text-ink">{draft ? "Marked as a draft: this is not published." : "This is the published drawing."}</p>
        <div className="flex justify-end gap-2">
          <Button className={TAP} onClick={onClose}>Close</Button>
          <Button className={TAP} variant="primary" onClick={() => window.print()}>Print or save as PDF</Button>
        </div>
      </div>
      {createPortal(<Sheet drawing={drawing} title={title} draft={draft} paper={paper} unit={unit} date={date} />, document.body)}
    </Dialog>
  );
}
