/**
 * Public benchmark figures for the demo use cases (brief 133). Mirror of data/benchmarks/sources.yml;
 * logic.test.ts checks every field agrees. Quote each with its source and year, never round it up,
 * and keep an industry figure tied to its industry.
 */
export type Industry = "all" | "automotive" | "fmcg";

export interface Benchmark {
  id: string;
  figure: string;
  industry: Industry;
  publisher: string;
  title: string;
  year: number;
  url: string;
  accessed: string;
}

const TCOD = "https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf";
const ACCESSED = "2026-12-09";

export const BENCHMARKS: readonly Benchmark[] = [
  { id: "siemens-tcod-2024", industry: "all", publisher: "Siemens", title: "The True Cost of Downtime 2024", year: 2024, url: TCOD, accessed: ACCESSED,
    figure: "Unplanned downtime costs the world's 500 largest companies about $1.4 trillion a year, 11% of their revenue (8% in 2019)." },
  { id: "siemens-tcod-2024-automotive", industry: "automotive", publisher: "Siemens", title: "The True Cost of Downtime 2024", year: 2024, url: TCOD, accessed: ACCESSED,
    figure: "Automotive: an hour of downtime costs $2.3 million." },
  { id: "siemens-tcod-2024-fmcg", industry: "fmcg", publisher: "Siemens", year: 2024, accessed: ACCESSED,
    title: "The true cost of an hour's downtime: an industry analysis (Siemens blog, July 2024, summarising TCOD 2024)",
    url: "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
    figure: "FMCG/CPG: an hour of downtime costs about $36,000." },
  { id: "abb-value-of-reliability", industry: "all", publisher: "ABB", title: "ABB Value of Reliability survey (news release)", year: 2023,
    url: "https://new.abb.com/news/detail/129763", accessed: ACCESSED,
    figure: "Most industrial respondents put the cost of sudden downtime at $10,000 to $500,000 per hour." },
  { id: "copia-code-downtime", industry: "all", publisher: "Copia Automation (reported by DevOps.com)", title: "Copia Automation survey on industrial code and downtime",
    year: 2024, url: "https://devops.com/?p=171518", accessed: ACCESSED,
    figure: "About half of downtime at surveyed large manufacturers is tied to industrial code changes, code confusion or PLC issues." },
  { id: "servicemax-user-error", industry: "all", publisher: "ServiceMax / Vanson Bourne (reported by CTE)", title: "ServiceMax / Vanson Bourne survey on unplanned downtime",
    year: 2017, url: "https://ctemag.com/node/26528", accessed: ACCESSED,
    figure: "User error causes 23% of unplanned downtime in manufacturing (9% in some other sectors)." },
  { id: "rockwell-1756-enbt", industry: "all", publisher: "Rockwell Automation", title: "1756-ENBT product page", year: 2021,
    url: "https://www.rockwellautomation.com/en-us/products/details.1756-enbt.html", accessed: ACCESSED,
    figure: "1756-ENBT was discontinued on December 31, 2021; the functional replacement is 1756-EN2T." },
  { id: "deloitte-mi-workforce-2024", industry: "all", publisher: "Deloitte and The Manufacturing Institute",
    title: "US manufacturing could need as many as 3.8 million new employees by 2033", year: 2024, accessed: ACCESSED,
    url: "https://www2.deloitte.com/us/en/pages/about-deloitte/articles/press-releases/us-manufacturing-could-need-new-employees-by-2033.html",
    figure: "US manufacturing may need 3.8 million workers from 2024 to 2033, and about 1.9 million of those jobs could go unfilled." },
];

export function benchmark(id: string): Benchmark {
  const b = BENCHMARKS.find((x) => x.id === id);
  if (!b) throw new Error(`Unknown benchmark ${id}`);
  return b;
}
