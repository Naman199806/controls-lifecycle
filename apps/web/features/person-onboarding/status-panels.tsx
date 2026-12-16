"use client";
/** Setup status per person for 226 My team, and "step 3 within 24 hours" per department for the adoption funnel
 *  (brief 228). Listed by name, never ranked. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { Card, CardHeader, Table, Td, Th } from "@/components/ui/primitives";
import * as api from "./api";
import type { Funnel, TeamStatus } from "./types";

const mark = (v: boolean) => (v ? "Yes" : "No");

export function SetupStatusPanel() {
  const [rows, setRows] = useState<TeamStatus[]>([]);
  // A help on top of My team, never a blocker: no data, no panel.
  useEffect(() => { let live = true; api.getStatus().then((r) => { if (live) setRows(r); }, () => {}); return () => { live = false; }; }, []);
  if (rows.length === 0) return null;
  return (
    <Card aria-label="Setup status" className="mt-4" data-testid="setup-status">
      <CardHeader title="Setup status" subtitle="Step 3 is each person's first real action. A reminder goes after 2 days without it, twice at most."
        actions={<Link className="text-sm text-accent-strong underline" href="/welcome/setup">Invite people</Link>} />
      <div className="overflow-x-auto">
        <Table>
          <thead><tr><Th>Name</Th><Th>Department</Th><Th>Invited</Th><Th>Signed in</Th><Th>Step 3 done</Th><Th>Reminders</Th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.person_id}><Td>{r.name}</Td><Td>{r.department ?? "Not set"}</Td><Td>{mark(r.invited)}</Td><Td>{mark(r.signed_in)}</Td><Td>{mark(r.step3)}</Td><Td>{r.nudges_sent}</Td></tr>
            ))}
          </tbody>
        </Table>
      </div>
    </Card>
  );
}

export function ActivationPanel() {
  const [rows, setRows] = useState<Funnel[]>([]);
  useEffect(() => { let live = true; api.getFunnel().then((r) => { if (live) setRows(r); }, () => {}); return () => { live = false; }; }, []);
  if (rows.length === 0) return null;
  return (
    <Card aria-label="Activation by department" className="mt-4" data-testid="activation">
      <CardHeader title="Did step 3 within 24 hours" subtitle="The activation measure, per department. Counts only." />
      <div className="overflow-x-auto">
        <Table>
          <thead><tr><Th>Department</Th><Th>Invited</Th><Th>Signed in</Th><Th>Step 3</Th><Th>Step 3 within 24 h</Th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.department_key} data-department={r.department_key}><Td>{r.name}</Td><Td>{r.invited}</Td><Td>{r.signed_in}</Td><Td>{r.step3}</Td><Td>{r.step3_24h}</Td></tr>
            ))}
          </tbody>
        </Table>
      </div>
    </Card>
  );
}
