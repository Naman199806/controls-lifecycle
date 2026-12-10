/** Offline samples: the API's real answers for the synthetic Line 3 data in
 *  services/api/tests/test_input_checks_routes_db.py (30 ordinary stops, then a stop table with a 900-minute typo,
 *  an overlap and a machine of another line). Pinned by test_web_sample_matches_the_rules. */
import before from "./sample-before-save.json";
import imp from "./sample-import.json";
import imports from "./sample-imports.json";
import type { InputChecksImport, InputChecksImportPage, InputChecksResult } from "./types";

export const SAMPLE_BEFORE_SAVE = before as InputChecksResult;
export const SAMPLE_IMPORT = imp as InputChecksImport;
export const SAMPLE_IMPORTS = imports as InputChecksImportPage;
/** The sample form entry: a 900-minute stop on Filler 1 (typed instead of 90). */
export const SAMPLE_STOP_MINUTES = 900;
export const SAMPLE_MACHINE = "Filler 1";
