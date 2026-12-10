/** Offline stand-in for GET /lines/{id}/adoption (no API configured): a fixed, synthetic two-week history so the
 *  page can be seen. The real signals and nudges come from rules.adoption on the server. */
import type { AdoptionView, LineAdoption } from "./types";

const SOURCE = "Adoption rules adoption-1.0.0 (brief 148, packages/rules/src/rules/adoption.py)";

export function mockAdoption(lineId: string, view: AdoptionView = "team", days = 30): LineAdoption {
  const coaching = view === "coaching";
  const people = coaching ? [
    { display_name: "Ana Torres", role: "maintenance", uses: 9, stops_helped: 5, last_used_at: "2027-01-15T09:12:00Z", channels: ["app", "floor"] },
    { display_name: "Ben Okafor", role: "maintenance", uses: 4, stops_helped: 3, last_used_at: "2027-01-14T22:40:00Z", channels: ["phone"] },
    { display_name: "Cy Lindqvist", role: "operator", uses: 0, stops_helped: 0, last_used_at: null, channels: [] },
    { display_name: "Dee Marsh", role: "engineer", uses: 3, stops_helped: 1, last_used_at: "2027-01-12T10:05:00Z", channels: ["app"] },
  ] : null;
  const never = coaching
    ? [{ rule: "never_used", audience: "coach" as const, title: "Cy Lindqvist has not used Racklore yet",
         detail: "On the line list since 2026-12-02 (operator). Coaching, not a score: ask what gets in the way and send the walkthrough.",
         try_this: [{ key: "walkthrough", label: "Send the two-minute walkthrough link" }], refs: ["u-cy"], source: SOURCE }]
    : [{ rule: "never_used", audience: "team" as const, title: "1 person on the line list has not used Racklore yet",
         detail: "Added more than 7 days ago with no use since. The line owner sees who in the coaching view; a short walkthrough at the start of a shift usually does it.",
         try_this: [{ key: "walkthrough", label: "Send the two-minute walkthrough link" }], refs: [], source: SOURCE }];
  return {
    line_id: lineId, view, coaching_available: true, days,
    start: "2026-12-17T00:00:00Z", end: "2027-01-16T00:00:00Z",
    handled: { stops: 14, handled: 9, share: 0.643, handled_ids: [], unhandled_ids: [] },
    median_minutes: 4.5,
    stops: [],
    by_shift: [
      { key: "Day", stops: 7, handled: 6, share: 0.857, uses: 11, median_minutes: 3 },
      { key: "Late", stops: 4, handled: 3, share: 0.75, uses: 5, median_minutes: 6 },
      { key: "Night", stops: 3, handled: 0, share: 0, uses: 0, median_minutes: null },
    ],
    by_day: [
      { key: "2027-01-12", stops: 3, handled: 3, share: 1, uses: 6, median_minutes: 3 },
      { key: "2027-01-13", stops: 2, handled: 2, share: 1, uses: 3, median_minutes: 5 },
      { key: "2027-01-14", stops: 4, handled: 2, share: 0.5, uses: 4, median_minutes: 6 },
      { key: "2027-01-15", stops: 5, handled: 2, share: 0.4, uses: 3, median_minutes: 4 },
    ],
    by_channel: [
      { channel: "app", label: "App", uses: 8, failures: 0, people: 3 },
      { channel: "phone", label: "Phone", uses: 4, failures: 0, people: 1 },
      { channel: "chat", label: "Slack / Teams", uses: 1, failures: 3, people: 0 },
      { channel: "floor", label: "Floor tablet", uses: 3, failures: 0, people: 1 },
    ],
    by_role: [
      { role: "engineer", members: 1, active: 1, uses: 3 },
      { role: "maintenance", members: 2, active: 2, uses: 13 },
      { role: "operator", members: 1, active: 0, uses: 0 },
    ],
    kinds: [
      { kind: "troubleshoot", label: "Opened troubleshooting", uses: 10 },
      { kind: "answer_rated", label: "Confirmed or rejected an answer", uses: 3 },
      { kind: "fix_logged", label: "Logged a fix", uses: 3 },
    ],
    people,
    nudges: [
      { rule: "shift_no_use", audience: "team", title: "3 stops in a row on the Night shift with no use of Racklore",
        detail: "Stops on Tue 13 Jan, Wed 14 Jan, Thu 15 Jan: nobody opened troubleshooting, rated an answer or logged a fix during them. Make it the easy thing to reach for at the next stop.",
        try_this: [{ key: "show_qr", label: "Show the QR code at the line, so a scan opens the machine" },
                   { key: "walkthrough", label: "Send the two-minute walkthrough link" }],
        refs: ["downtime:n1", "downtime:n2", "downtime:n3"], source: SOURCE },
      { rule: "channel_failing", audience: "team", title: "Slack / Teams is failing: 3 of 4 tries did not get an answer",
        detail: "People tried to use Racklore from Slack / Teams and it did not work, so they will stop trying. Fix the channel before the next stop.",
        try_this: [{ key: "check_chat_channel", label: "Check the Slack or Teams channel is mapped to this line and the bot is installed" }],
        refs: ["chat:c1", "chat:c2", "chat:c3"], source: SOURCE },
      ...never,
    ],
    has_shift_calendar: true, has_chat_channel: true, source: SOURCE,
  };
}
