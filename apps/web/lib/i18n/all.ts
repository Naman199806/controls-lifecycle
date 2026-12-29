/** Both languages at once, for scripts and tests (the review sheet, catalog checks). The app uses ./index or ./shell. */
import { addSpanish } from "./es-words";
import { connectCatalogs } from "./connect-catalog";
import { catalogs } from "./index";
import { kpiLiveCatalogs } from "./kpilive-catalog";
import { machineTestCatalogs } from "./machinetest-catalog";
import { apiKeysCatalogs } from "./apikeys-catalog";
import { sourceCatalogs } from "./source-catalog";
import { settingsNavCatalogs } from "./settingsnav-catalog";
import { rawKeptCatalogs } from "./rawkept-catalog";
import { spanish } from "./words-es";

addSpanish(spanish);
Object.assign(catalogs.en, connectCatalogs.en, kpiLiveCatalogs.en, machineTestCatalogs.en, apiKeysCatalogs.en, sourceCatalogs.en, settingsNavCatalogs.en, rawKeptCatalogs.en);

export * from "./index";
