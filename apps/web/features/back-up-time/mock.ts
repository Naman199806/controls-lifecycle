/** Offline demo (no API configured): the rule's real answers for three synthetic histories (pinned by
 *  services/api/tests/test_back_up_time_routes.py::test_web_samples_match_the_rule). */
import samples from "./samples.json";
import { sampleKey } from "./logic";
import type { BackUpTimeEstimate, BackUpTimeQuery } from "./types";

export const SAMPLES = samples as Record<"estimate" | "fallback" | "none", BackUpTimeEstimate>;

export function mockEstimate(q: BackUpTimeQuery): BackUpTimeEstimate {
  return SAMPLES[sampleKey(q)];
}
