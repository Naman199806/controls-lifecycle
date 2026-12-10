/** Offline data: the API's real answer for the synthetic sample line (pinned by
 *  services/api/tests/test_what_changed_routes.py::test_web_sample_matches_the_rules). */
import sample from "./sample.json";
import type { WhatChanged, WhatChangedPhrase } from "./types";

export function mockWhatChanged(lineId: string): WhatChanged {
  return { ...(sample as WhatChanged), line_id: lineId };
}

/** Offline there is no model: the card stays the rule's own text, as the server does without a provider. */
export function mockPhrase(lineId: string): WhatChangedPhrase {
  const s = sample as WhatChanged;
  return {
    line_id: lineId, label: "Rule result", ai_status: "not_configured", text: s.result.card.text,
    rule_text: s.result.card.text, cites: s.result.card.driver_refs, dropped: 0,
  };
}
