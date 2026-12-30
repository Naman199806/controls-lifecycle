/** Both languages at once, for scripts and tests (the review sheet, catalog checks). The app uses ./index or ./shell. */
import { addSpanish } from "./es-words";
import { connectCatalogs } from "./connect-catalog";
import { catalogs } from "./index";
import { kpiLiveCatalogs } from "./kpilive-catalog";
import { machineTestCatalogs } from "./machinetest-catalog";
import { identityCatalogs } from "./identity-catalog";
import { apiKeysCatalogs } from "./apikeys-catalog";
import { beforeVisitCatalogs } from "./beforevisit-catalog";
import { sourceCatalogs } from "./source-catalog";
import { settingsNavCatalogs } from "./settingsnav-catalog";
import { rawKeptCatalogs } from "./rawkept-catalog";
import { spanish } from "./words-es";

addSpanish(spanish);
<<<<<<< HEAD
<<<<<<< HEAD
Object.assign(catalogs.en, connectCatalogs.en, kpiLiveCatalogs.en, machineTestCatalogs.en, apiKeysCatalogs.en, sourceCatalogs.en, settingsNavCatalogs.en, rawKeptCatalogs.en);
=======
Object.assign(catalogs.en, connectCatalogs.en, kpiLiveCatalogs.en, machineTestCatalogs.en, identityCatalogs.en, apiKeysCatalogs.en, sourceCatalogs.en, settingsNavCatalogs.en);
>>>>>>> origin/Naman199806/377-The-PLC-says-who-it-is
=======
Object.assign(catalogs.en, connectCatalogs.en, kpiLiveCatalogs.en, machineTestCatalogs.en, apiKeysCatalogs.en, sourceCatalogs.en, settingsNavCatalogs.en, beforeVisitCatalogs.en);
>>>>>>> origin/Naman199806/378-Know-before-you-go

export * from "./index";
