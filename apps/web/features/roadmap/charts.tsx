"use client";
/** Risk points over the plan years and spend per year against the budget cap, drawn by the chart kit (249). */
import { Bars } from "@/components/charts/bars";
import { LineTrend } from "@/components/charts/line-trend";

/** Risk points now and at the end of each plan year. */
export function RiskChart({ points, title = "Risk points over the plan" }: { points: { label: string; risk: number }[]; title?: string }) {
  return <LineTrend title={title} hideTitle caption="risk points" unit="" series={[{ key: "risk", label: "Risk points", points: points.map((p) => ({ key: p.label, label: p.label, value: p.risk })) }]} />;
}

/** Spend per year (high end) as bars, with the year's budget cap as a dashed tick when there is one. Over budget is the warning colour. */
export function SpendChart({ years, title = "Spend per year (high end) and budget cap" }: {
  years: { year: number; spend: number; budget: number | null; over?: boolean }[]; title?: string;
}) {
  return <Bars title={title} hideTitle caption="high end, dashed tick = budget cap" unit="cost"
    points={years.map((y) => ({ key: String(y.year), label: String(y.year), value: y.spend, goal: y.budget, worse: y.over }))} />;
}
