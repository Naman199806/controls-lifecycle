/** The one cost-of-downtime figure the demo uses until a plant gives its own. A public benchmark, labelled as one
 *  wherever it is shown: Results (features/impact) and the pilot onboarding tracker (features/onboarding) both read it. */
export const DOWNTIME_BENCHMARK = {
  cost_per_hour: 36_000,
  label: "Benchmark, not this plant's figure",
  source: "Siemens, The True Cost of Downtime 2024 (blog summary, July 2024): FMCG/CPG, about $36,000 per hour of downtime.",
  url: "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
} as const;
